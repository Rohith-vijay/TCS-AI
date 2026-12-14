"""Weekly demand forecast per store x product: seasonal-naive baseline + one global XGBoost model.

- Panel: S series x T weeks (t = T-1 is the latest full week ending on last_day).
- Features for week t: lags 1, 2, 4, 52; rolling means 4 / 8; week of year; festival flag (Oct-Nov); price;
  store and category ids.
- Trained only on non-promo, in-stock weeks (target week). Multi-quantile objective: q0.1 / q0.5 / q0.9.
- 8-week backtest (one-step ahead, actual lags): per series, XGBoost is used only where its WAPE beats the
  seasonal-naive baseline; elsewhere the baseline is kept with an empirical band.
- 4-week horizon, recursive (predicted weeks feed later lags). "insufficient_history" under 12 weeks.
"""
import warnings
from datetime import date, timedelta

import numpy as np
import pandas as pd
import xgboost as xgb

from app.ai import forecast as fc

VERSION = "xgb-global-q-1"
HORIZON = 4
BACKTEST_WEEKS = 8
MIN_HISTORY = 12
QUANTILES = np.array([0.1, 0.5, 0.9])
FESTIVAL_WEEKS = set(range(40, 48))  # ISO weeks ~ early Oct to late Nov (Navratri, Diwali)
FEATURES = ["lag1", "lag2", "lag4", "lag52", "roll4", "roll8", "woy", "festival", "price", "store", "category"]
XGB_PARAMS = dict(n_estimators=120, max_depth=5, learning_rate=0.12, subsample=0.7, colsample_bytree=0.8, max_bin=64,
                  tree_method="hist", objective="reg:quantileerror", quantile_alpha=QUANTILES, n_jobs=-1,
                  random_state=42)


class Panel:
    """Dense matrices built from weekly rows (store_id, product_id, w, units, revenue, promo, oos)."""

    def __init__(self, weekly: pd.DataFrame, series: pd.DataFrame, last_day: date, n_weeks: int):
        self.series = series.reset_index(drop=True)  # store_id, product_id, first_day, price, store_idx, category_idx
        self.last_day = last_day
        self.T = n_weeks
        S = len(self.series)
        key = pd.MultiIndex.from_frame(self.series[["store_id", "product_id"]])
        agg = weekly.set_index(["store_id", "product_id", "w"])

        def mat(col, fill):
            if agg.empty:
                return np.full((S, n_weeks), fill, dtype=float)
            m = agg[col].astype(float).unstack("w").reindex(index=key, columns=range(n_weeks))
            return m.fillna(fill).to_numpy(dtype=float)[:, ::-1]  # column 0 = oldest week

        self.Y = mat("units", 0.0)
        self.P = mat("promo", 0.0) > 0
        self.O = mat("oos", 0.0) > 0
        revenue = mat("revenue", 0.0)
        list_price = self.series["price"].to_numpy(dtype=float)[:, None]
        with np.errstate(divide="ignore", invalid="ignore"):
            self.PR = np.where(self.Y > 0, revenue / self.Y, list_price)
        self.PR = np.where(np.isfinite(self.PR), self.PR, list_price)
        hist = ((pd.Timestamp(last_day) - pd.to_datetime(self.series["first_day"])).dt.days // 7 + 1).to_numpy()
        self.history = np.clip(hist, 0, None)
        self.first_t = np.clip(n_weeks - self.history, 0, n_weeks)  # first column with data
        week_end = [last_day - timedelta(days=7 * (n_weeks - 1 - t)) for t in range(n_weeks + HORIZON)]
        self.woy = np.array([d.isocalendar()[1] for d in week_end], dtype=float)
        self.store = self.series["store_idx"].to_numpy(dtype=float)
        self.category = self.series["category_idx"].to_numpy(dtype=float)
        self.list_price = list_price[:, 0]


def _rows(pn: Panel, Y: np.ndarray, s: np.ndarray, t: np.ndarray, price: np.ndarray) -> pd.DataFrame:
    """Feature rows for (series s, week t) using matrix Y (which may contain predicted future weeks)."""
    def lag(k):
        tt = t - k
        ok = (tt >= pn.first_t[s]) & (tt >= 0)
        return np.where(ok, Y[s, np.clip(tt, 0, Y.shape[1] - 1)], np.nan)

    lags = {k: lag(k) for k in range(1, 9)}
    roll4 = np.nanmean(np.stack([lags[k] for k in range(1, 5)]), axis=0) if len(s) else np.array([])
    roll8 = np.nanmean(np.stack([lags[k] for k in range(1, 9)]), axis=0) if len(s) else np.array([])
    woy = pn.woy[t]
    return pd.DataFrame({
        "lag1": lags[1], "lag2": lags[2], "lag4": lags[4], "lag52": lag(52), "roll4": roll4, "roll8": roll8,
        "woy": woy, "festival": np.isin(woy, list(FESTIVAL_WEEKS)).astype(float), "price": price,
        "store": pn.store[s], "category": pn.category[s],
    })[FEATURES]


def _clean_rows(pn: Panel, t_from: int, t_to: int):
    s, t = np.meshgrid(np.arange(len(pn.series)), np.arange(t_from, t_to), indexing="ij")
    s, t = s.ravel(), t.ravel()
    keep = (~pn.P[s, t]) & (~pn.O[s, t]) & (t >= pn.first_t[s] + 4)
    return s[keep], t[keep]


def _baseline_one_step(pn: Panel, s: np.ndarray, t: np.ndarray) -> np.ndarray:
    """Seasonal naive at week t: mean of up to 4 most recent clean weeks x last-year seasonal index."""
    vals = np.full((len(s), 12), np.nan)
    for i, k in enumerate(range(1, 13)):
        tt = t - k
        ok = (tt >= pn.first_t[s]) & (tt >= 0)
        tt_c = np.clip(tt, 0, None)
        clean = ok & ~pn.P[s, tt_c] & ~pn.O[s, tt_c]
        vals[:, i] = np.where(clean, pn.Y[s, tt_c], np.nan)
    ranks = np.cumsum(~np.isnan(vals), axis=1)
    vals = np.where(ranks <= 4, vals, np.nan)
    base = np.where(np.isnan(vals).all(axis=1), 0.0, np.nanmean(np.where(np.isnan(vals), np.nan, vals), axis=1))
    ly = t - 52
    ok_ly = ly - 4 >= pn.first_t[s]
    ly_c = np.clip(ly, 0, None)
    ly_base = np.mean(np.stack([pn.Y[s, np.clip(ly - k, 0, None)] for k in range(1, 5)]), axis=0)
    with np.errstate(divide="ignore", invalid="ignore"):
        idx = np.where(ok_ly & (ly_base > 0), np.clip(pn.Y[s, ly_c] / ly_base, *fc.INDEX_CLIP), 1.0)
    return base * idx


def _wape(y, yhat, groups, n):
    err = np.bincount(groups, weights=np.abs(y - yhat), minlength=n)
    tot = np.bincount(groups, weights=y, minlength=n)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(tot > 0, err / tot, np.nan), float(err.sum() / tot.sum()) if tot.sum() > 0 else None


def run(weekly: pd.DataFrame, series: pd.DataFrame, last_day: date, n_weeks: int = 104) -> tuple[pd.DataFrame, dict]:
    with warnings.catch_warnings():  # nanmean over all-missing lags is expected for young series
        warnings.simplefilter("ignore", RuntimeWarning)
        return _run(weekly, series, last_day, n_weeks)


def _run(weekly: pd.DataFrame, series: pd.DataFrame, last_day: date, n_weeks: int) -> tuple[pd.DataFrame, dict]:
    """weekly: store_id, product_id, w (0 = week ending last_day), units, revenue, promo, oos.
    series: store_id, product_id, first_day, price, store_idx, category_idx.
    Returns (one row per series with method, weekly/lower/upper lists, status, wape) and metrics."""
    pn = Panel(weekly, series, last_day, n_weeks)
    S, T = len(pn.series), pn.T
    metrics: dict = {"series": S, "weeks": T, "version": VERSION}

    # ---- 8-week backtest
    s_tr, t_tr = _clean_rows(pn, 0, T - BACKTEST_WEEKS)
    s_bt, t_bt = _clean_rows(pn, T - BACKTEST_WEEKS, T)
    use_xgb = np.zeros(S, dtype=bool)
    ratio_q = (0.6, 1.5)
    if len(s_tr) > 200 and len(s_bt) > 0:
        m_bt = xgb.XGBRegressor(**XGB_PARAMS).fit(_rows(pn, pn.Y, s_tr, t_tr, pn.PR[s_tr, t_tr]), pn.Y[s_tr, t_tr])
        pred_bt = np.clip(m_bt.predict(_rows(pn, pn.Y, s_bt, t_bt, pn.PR[s_bt, t_bt]))[:, 1], 0, None)
        base_bt = _baseline_one_step(pn, s_bt, t_bt)
        y_bt = pn.Y[s_bt, t_bt]
        w_x, g_x = _wape(y_bt, pred_bt, s_bt, S)
        w_b, g_b = _wape(y_bt, base_bt, s_bt, S)
        use_xgb = np.nan_to_num(w_x, nan=np.inf) < np.nan_to_num(w_b, nan=np.inf)
        with np.errstate(divide="ignore", invalid="ignore"):
            r = y_bt[base_bt > 0] / base_bt[base_bt > 0]
        if len(r):
            ratio_q = (float(np.quantile(r, 0.1)), float(np.quantile(r, 0.9)))
        metrics["backtest"] = {"weeks": BACKTEST_WEEKS, "rows": int(len(y_bt)), "wape_xgboost": round(g_x, 4),
                               "wape_baseline": round(g_b, 4),
                               "wape_chosen": round(float(np.abs(y_bt - np.where(use_xgb[s_bt], pred_bt, base_bt))
                                                          .sum() / max(y_bt.sum(), 1e-9)), 4)}
        per_series_x, per_series_b = w_x, w_b
    else:
        per_series_x = per_series_b = np.full(S, np.nan)
        metrics["backtest"] = None

    # ---- final model on all clean weeks, recursive 4-week forecast
    s_all, t_all = _clean_rows(pn, 0, T)
    q = np.zeros((S, HORIZON, 3))
    if len(s_all) > 200:
        model = xgb.XGBRegressor(**XGB_PARAMS).fit(_rows(pn, pn.Y, s_all, t_all, pn.PR[s_all, t_all]),
                                                   pn.Y[s_all, t_all])
        Yx = np.concatenate([pn.Y, np.zeros((S, HORIZON))], axis=1)
        s_idx = np.arange(S)
        for h in range(HORIZON):
            t = np.full(S, T + h)
            p = np.clip(model.predict(_rows(pn, Yx, s_idx, t, pn.list_price)), 0, None)
            p.sort(axis=1)  # keep quantiles ordered
            q[:, h, :] = p
            Yx[:, T + h] = p[:, 1]
        metrics["train_rows"] = int(len(s_all))
        importance = model.get_booster().get_score(importance_type="gain")
        total = sum(importance.values()) or 1.0
        metrics["feature_importance"] = {k: round(v / total, 4) for k, v in
                                         sorted(importance.items(), key=lambda kv: -kv[1])}
    else:
        use_xgb[:] = False

    # ---- seasonal-naive baseline for every series (existing tested implementation)
    first = pn.series[["store_id", "product_id", "first_day"]]
    wk = weekly[weekly["w"] < fc.N_WEEKS].rename(columns={})[["store_id", "product_id", "w", "units", "promo", "oos"]]
    base = fc.forecast_weekly(wk.assign(promo=wk["promo"] > 0, oos=wk["oos"] > 0), last_day, first)
    base_w = np.array(base["weekly"].tolist(), dtype=float).reshape(S, HORIZON)

    use_xgb &= pn.history >= MIN_HISTORY
    point = np.where(use_xgb[:, None], q[:, :, 1], base_w)
    lower = np.where(use_xgb[:, None], np.minimum(q[:, :, 0], point), base_w * min(ratio_q[0], 1.0))
    upper = np.where(use_xgb[:, None], np.maximum(q[:, :, 2], point), base_w * max(ratio_q[1], 1.0))

    out = pn.series[["store_id", "product_id"]].copy()
    out["method"] = np.where(use_xgb, "xgboost", "seasonal_naive")
    out["status"] = np.where(pn.history < MIN_HISTORY, "insufficient_history", "ok")
    out["history_weeks"] = pn.history
    out["weekly"] = [list(np.round(r, 3)) for r in point]
    out["lower"] = [list(np.round(r, 3)) for r in lower]
    out["upper"] = [list(np.round(r, 3)) for r in upper]
    out["seasonal_index"] = base["seasonal_index"].values
    out["base_weekly"] = base["base_weekly"].values
    out["clean_weeks"] = base["clean_weeks"].values
    out["wape_xgboost"] = np.round(per_series_x, 4)
    out["wape_baseline"] = np.round(per_series_b, 4)
    metrics["xgboost_share"] = round(float(use_xgb.mean()), 4) if S else 0.0
    metrics["insufficient_history"] = int((pn.history < MIN_HISTORY).sum())
    metrics["band"] = {"baseline_ratio_q10": round(ratio_q[0], 3), "baseline_ratio_q90": round(ratio_q[1], 3)}
    return out, metrics
