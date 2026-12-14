"""Candidate (store, product) items per objective. Excluded first: zero available stock, missing cost or
price, inactive products."""
import numpy as np
import pandas as pd

EXCESS_COVER_DAYS = 60
GROW_RATE_QUANTILE = 0.70
PROTECT_MARGIN_HEADROOM = 5.0  # pct points above the policy minimum at full price


MIN_SEGMENT_PRESENCE = 0.02


def build(inv: pd.DataFrame, objective: str, window_days: int, min_margin_pct: float,
          segment_presence: dict | None = None) -> tuple[pd.DataFrame, dict]:
    """inv: store_id, product_id, category_id, status (product), on_hand, reserved, cost_price, selling_price,
    window_units (baseline forecast for the campaign window), forecast_status.
    segment_presence: store_id -> share of the target segment's sales in that store (stores < 2% are dropped).
    Returns (candidates with available / daily_rate / days_of_cover, excluded counts)."""
    df = inv.copy()
    df["available"] = (df["on_hand"] - df["reserved"]).clip(lower=0)
    excluded = {
        "zero_stock": int((df["available"] <= 0).sum()),
        "missing_cost_or_price": int((df["cost_price"].isna() | df["selling_price"].isna()
                                      | (df["cost_price"] <= 0) | (df["selling_price"] <= 0)).sum()),
        "inactive": int((df["status"] != "active").sum()),
    }
    low_presence = pd.Series(False, index=df.index)
    if segment_presence is not None:
        low_presence = df["store_id"].map(lambda s: segment_presence.get(s, 0.0) < MIN_SEGMENT_PRESENCE)
    excluded["low_segment_presence"] = int(low_presence.sum())
    keep = (~low_presence & (df["available"] > 0) & df["cost_price"].notna() & df["selling_price"].notna()
            & (df["cost_price"] > 0) & (df["selling_price"] > 0) & (df["status"] == "active"))
    df = df[keep].copy()
    df["daily_rate"] = df["window_units"] / max(window_days, 1)
    df["days_of_cover"] = np.where(df["daily_rate"] > 0, df["available"] / df["daily_rate"].where(
        df["daily_rate"] > 0, 1), np.inf)
    df["margin_pct_full"] = (df["selling_price"] - df["cost_price"]) / df["selling_price"] * 100

    if objective == "clear_excess":
        sel = df["days_of_cover"] > EXCESS_COVER_DAYS
    elif objective == "grow_revenue":
        threshold = df.loc[df["daily_rate"] > 0, "daily_rate"].quantile(GROW_RATE_QUANTILE) if (
            df["daily_rate"] > 0).any() else np.inf
        sel = (df["daily_rate"] >= threshold) & (df["days_of_cover"] >= window_days * 1.5)
    elif objective == "protect_margin":
        sel = (df["daily_rate"] > 0) & (df["margin_pct_full"] >= min_margin_pct + PROTECT_MARGIN_HEADROOM)
    else:
        raise ValueError(f"unknown objective {objective}")
    return df[sel].reset_index(drop=True), excluded
