"""Baseline forecast per (store, product).

weekly forecast for future week h (1..4) =
    mean(units of the last 4 non-promo, in-stock weeks)
  x seasonal index_h = units(same week last year) / mean(units of those 4 base weeks last year)

Week w = number of whole weeks before last_day (w=0 is the 7 days ending on last_day). Days without a
SalesDaily row count as 0 units. "insufficient_history" if the series has < 12 weeks of history.
"""
from datetime import date

import numpy as np
import pandas as pd

HORIZON = 4
BASE_WEEKS = 4
LOOKBACK = 12       # search the last 12 weeks for 4 clean ones
MIN_HISTORY = 12
YEAR = 52
INDEX_CLIP = (0.5, 3.0)
N_WEEKS = YEAR + LOOKBACK  # 0..63


def windows(last_day: date) -> list[tuple[date, date]]:
    """Day ranges that forecast() needs: recent LOOKBACK weeks and the same weeks last year."""
    ts = pd.Timestamp(last_day)
    recent = ((ts - pd.Timedelta(days=LOOKBACK * 7 - 1)).date(), last_day)
    ly = ((ts - pd.Timedelta(days=N_WEEKS * 7 - 1)).date(), (ts - pd.Timedelta(days=(YEAR - HORIZON) * 7)).date())
    return [recent, ly]


def weekly_from_daily(sales: pd.DataFrame, last_day: date) -> pd.DataFrame:
    """daily rows -> store_id, product_id, w, units, promo, oos (w = whole weeks before last_day)."""
    df = sales.copy()
    df["w"] = (pd.Timestamp(last_day) - pd.to_datetime(df["day"])).dt.days // 7
    df = df[(df["w"] >= 0) & (df["w"] < N_WEEKS)]
    return df.groupby(["store_id", "product_id", "w"], as_index=False).agg(
        units=("units", "sum"), promo=("is_promo", "any"), oos=("was_out_of_stock", "any"))


def week_buckets(last_day: date) -> list[tuple[int, date, date]]:
    """(w, first day, last day) for every week forecast() reads: 0..LOOKBACK-1 and YEAR-HORIZON..N_WEEKS-1."""
    ts = pd.Timestamp(last_day)
    ws = list(range(LOOKBACK)) + list(range(YEAR - HORIZON, N_WEEKS))
    return [(w, (ts - pd.Timedelta(days=7 * w + 6)).date(), (ts - pd.Timedelta(days=7 * w)).date()) for w in ws]


def _matrices(weekly: pd.DataFrame, keys: pd.MultiIndex):
    agg = weekly.set_index(["store_id", "product_id", "w"])

    def mat(col, fill):
        if agg.empty:
            return np.full((len(keys), N_WEEKS), fill, dtype=float if col == "units" else bool)
        m = agg[col].astype(float).unstack("w").reindex(index=keys, columns=range(N_WEEKS))
        return m.fillna(float(fill)).to_numpy(dtype=float).astype(float if col == "units" else bool)

    return mat("units", 0.0), mat("promo", False), mat("oos", False)


def forecast(sales: pd.DataFrame, last_day: date, first_days: pd.DataFrame) -> pd.DataFrame:
    """sales: daily store_id, product_id, day, units, is_promo, was_out_of_stock (windows() ranges suffice)."""
    return forecast_weekly(weekly_from_daily(sales, last_day), last_day, first_days)


def forecast_weekly(weekly: pd.DataFrame, last_day: date, first_days: pd.DataFrame) -> pd.DataFrame:
    """weekly: store_id, product_id, w, units, promo, oos (see weekly_from_daily / week_buckets).
    first_days: store_id, product_id, first_day  (defines the series to forecast).
    Returns per series: status, history_weeks, base_weekly, clean_weeks, seasonal_index[4], weekly[4]."""
    if first_days.empty:
        return pd.DataFrame(columns=["store_id", "product_id", "status", "history_weeks", "base_weekly",
                                     "clean_weeks", "seasonal_index", "weekly"])
    keys = pd.MultiIndex.from_frame(first_days[["store_id", "product_id"]])
    units, promo, oos = _matrices(weekly, keys)
    history = ((pd.Timestamp(last_day) - pd.to_datetime(first_days["first_day"])).dt.days // 7 + 1).to_numpy()

    clean = ~(promo[:, :LOOKBACK] | oos[:, :LOOKBACK])
    # weeks before the series existed are not "clean zero weeks"
    clean &= np.arange(LOOKBACK)[None, :] < history[:, None]
    take = clean & (np.cumsum(clean, axis=1) <= BASE_WEEKS)
    n_take = take.sum(axis=1)
    recent = units[:, :LOOKBACK]
    fallback = recent[:, :BASE_WEEKS].mean(axis=1)
    base = np.where(n_take > 0, (recent * take).sum(axis=1) / np.maximum(n_take, 1), fallback)

    ly_base_weeks = units[:, YEAR:YEAR + LOOKBACK]
    ly_base = np.where(n_take > 0, (ly_base_weeks * take).sum(axis=1) / np.maximum(n_take, 1),
                       ly_base_weeks[:, :BASE_WEEKS].mean(axis=1))
    has_ly = history >= YEAR + LOOKBACK
    idx = np.ones((len(keys), HORIZON))
    for h in range(1, HORIZON + 1):
        ly_week = units[:, YEAR - h]
        with np.errstate(divide="ignore", invalid="ignore"):
            raw = np.where(ly_base > 0, ly_week / ly_base, 1.0)
        idx[:, h - 1] = np.where(has_ly & (ly_base > 0), np.clip(raw, *INDEX_CLIP), 1.0)
    weekly = base[:, None] * idx

    out = first_days[["store_id", "product_id"]].reset_index(drop=True).copy()
    out["status"] = np.where(history < MIN_HISTORY, "insufficient_history", "ok")
    out["history_weeks"] = history
    out["base_weekly"] = base.round(3)
    out["clean_weeks"] = n_take
    out["seasonal_index"] = [list(np.round(r, 3)) for r in idx]
    out["weekly"] = [list(np.round(r, 3)) for r in weekly]
    return out


def window_units(weekly: list[float], last_day: date, start: date, end: date) -> float:
    """Expected baseline units for [start, end] using the 4 forecast weeks (later days reuse week 4)."""
    total = 0.0
    for d in pd.date_range(start, end, freq="D"):
        offset = max(1, (d.date() - last_day).days)
        h = min(HORIZON, (offset + 6) // 7)
        total += weekly[h - 1] / 7.0
    return total


def aggregate_forecast(daily_totals: pd.DataFrame, last_day: date) -> list[float]:
    """Forecast for a single aggregated series (dashboard). daily_totals: day, units."""
    df = daily_totals.assign(store_id="all", product_id="all", is_promo=False, was_out_of_stock=False)
    first = pd.DataFrame({"store_id": ["all"], "product_id": ["all"], "first_day": [df["day"].min()]})
    return forecast(df, last_day, first).iloc[0]["weekly"]
