"""Promo uplift. Elasticity per category is estimated log-log from past promo episodes:
    ln(promo units / baseline units) = e x -ln(1 - discount)     (weighted least squares through the origin)
and applied as expected_units(d) = forecast x (1 + e x d). Fewer than 5 usable episodes -> default 1.5."""
from datetime import timedelta

import numpy as np
import pandas as pd

VERSION = "loglog-wls-1"
DEFAULT_ELASTICITY = 1.5
MIN_PROMOS = 5
BASELINE_DAYS = 28
CLIP = (0.0, 6.0)
MAX_GAP = 3


def promo_episodes(promo_rows: pd.DataFrame) -> pd.DataFrame:
    """promo_rows: store_id, product_id, day, units, discount_pct (only is_promo rows).
    Promo days of one series form one episode while gaps are <= MAX_GAP days (days with no sales have no row).
    promo_days counts calendar days from first to last promo row."""
    if promo_rows.empty:
        return pd.DataFrame(columns=["store_id", "product_id", "start", "end", "promo_days", "promo_units",
                                     "discount"])
    df = promo_rows.sort_values(["store_id", "product_id", "day"]).copy()
    df["day"] = pd.to_datetime(df["day"])
    gap = df.groupby(["store_id", "product_id"])["day"].diff().dt.days.gt(MAX_GAP).fillna(True)
    gap.iloc[:] = gap.to_numpy() | (df[["store_id", "product_id"]] != df[["store_id", "product_id"]].shift()).any(
        axis=1).to_numpy()
    df["ep"] = gap.cumsum()
    ep = df.groupby("ep").agg(store_id=("store_id", "first"), product_id=("product_id", "first"),
                              start=("day", "min"), end=("day", "max"),
                              promo_units=("units", "sum"), discount=("discount_pct", "median"))
    ep["promo_days"] = (ep["end"] - ep["start"]).dt.days + 1
    ep["discount"] = ep["discount"].astype(float) / 100.0
    ep["start"] = ep["start"].dt.date
    ep["end"] = ep["end"].dt.date
    return ep.reset_index(drop=True)


def episode_lifts(episodes: pd.DataFrame, baseline_rows: pd.DataFrame) -> pd.DataFrame:
    """baseline_rows: store_id, product_id, day, units, is_promo, was_out_of_stock for the 28 days before
    each episode. Missing days count as 0 units; promo or out-of-stock days are excluded from the baseline."""
    if episodes.empty:
        return episodes.assign(baseline_daily=[], promo_daily=[], lift=[], elasticity=[])
    b = baseline_rows.drop_duplicates(["store_id", "product_id", "day"]).copy()
    b["day"] = pd.to_datetime(b["day"]).dt.date
    rows = []
    grouped = {k: g for k, g in b.groupby(["store_id", "product_id"])}
    for e in episodes.itertuples(index=False):
        g = grouped.get((e.store_id, e.product_id))
        lo = e.start - timedelta(days=BASELINE_DAYS)
        if g is not None:
            w = g[(g["day"] >= lo) & (g["day"] < e.start)]
            excluded = int((w["is_promo"] | w["was_out_of_stock"]).sum())
            units = float(w.loc[~(w["is_promo"] | w["was_out_of_stock"]), "units"].sum())
        else:
            excluded, units = 0, 0.0
        days = BASELINE_DAYS - excluded
        baseline = units / days if days >= 7 else np.nan
        promo = e.promo_units / e.promo_days
        rows.append((baseline, promo))
    out = episodes.copy()
    out["baseline_daily"] = [r[0] for r in rows]
    out["promo_daily"] = [r[1] for r in rows]
    out["lift"] = out["promo_daily"] / out["baseline_daily"]
    out["elasticity"] = ((out["lift"] - 1) / out["discount"]).clip(*CLIP)
    return out


def category_elasticity(lifts: pd.DataFrame, product_category: dict, min_promos: int = MIN_PROMOS,
                        default: float = DEFAULT_ELASTICITY) -> dict:
    """Log-log elasticity per category, weighted by each episode's expected (baseline) units."""
    out = {c: {"elasticity": default, "promos": 0, "source": "default", "value_kind": "estimate"}
           for c in set(product_category.values())}
    if lifts.empty:
        return out
    v = lifts[np.isfinite(lifts["baseline_daily"]) & (lifts["baseline_daily"] > 0) & (lifts["discount"] > 0)
              & (lifts["discount"] < 1)].copy()
    v["category"] = v["product_id"].map(product_category)
    v["expected"] = v["baseline_daily"] * v["promo_days"]
    v["x"] = -np.log1p(-v["discount"])                                   # -ln(1 - d)
    v["y"] = np.log((v["promo_units"] + 0.5) / (v["expected"] + 0.5))   # ln(lift), smoothed for small counts
    for c, g in v.groupby("category"):
        if len(g) < min_promos or g["expected"].sum() <= 0:
            out[c] = {"elasticity": default, "promos": int(len(g)), "source": "default", "value_kind": "estimate"}
            continue
        w = g["expected"]
        e = float((w * g["x"] * g["y"]).sum() / (w * g["x"] ** 2).sum())
        lift = float(g["promo_units"].sum() / g["expected"].sum())
        out[c] = {"elasticity": round(float(np.clip(e, *CLIP)), 3), "promos": int(len(g)), "lift": round(lift, 3),
                  "source": "learned", "value_kind": "estimate", "method": "log-log WLS"}
    return out


def expected_units(forecast_units: float, elasticity: float, discount: float) -> float:
    return forecast_units * (1 + elasticity * discount)
