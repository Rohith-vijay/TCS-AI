"""Feasibility of each candidate x discount step against stock and policy, with reason codes.

rejected : MISSING_COST_OR_PRICE, DISCOUNT_ABOVE_MAX, MARGIN_BELOW_MIN, STOCK_SHORT (available < expected),
           OVER_BUDGET (this option alone costs more than the budget), OVERLAPPING_CAMPAIGN (store x product already
           in an approved/scheduled/active campaign overlapping the window)
flagged  : STOCK_SHORT (available covers expected units but not the safety buffer), NEEDS_FINANCE_REVIEW,
           INSUFFICIENT_HISTORY, DATE_OUTSIDE_WINDOW (window starts in the past or ends beyond the 4-week forecast)
Stock need = expected units x (1 + buffer); available = on hand - reservations.
feasible : none of the above
"""
import math

import pandas as pd

from app.ai.uplift import expected_units

STEPS = (0.05, 0.10, 0.15, 0.20, 0.25, 0.30)
HARD = {"MISSING_COST_OR_PRICE", "DISCOUNT_ABOVE_MAX", "MARGIN_BELOW_MIN", "OVER_BUDGET", "OVERLAPPING_CAMPAIGN"}


def check(*, available: float, cost: float | None, price: float | None, baseline_units: float, elasticity: float,
          discount: float, policy: dict, insufficient_history: bool = False, budget: float | None = None,
          overlapping: bool = False, outside_window: bool = False) -> dict:
    """Evaluate one candidate at one discount (fraction). policy: min_margin_pct, max_discount_pct,
    safety_buffer_pct, finance_review_discount_pct (all in percent)."""
    reasons, hard = [], False
    units = expected_units(baseline_units, elasticity, discount)
    out = {"discount": discount, "expected_units": round(units, 3), "available": available}
    if cost is None or price is None or (isinstance(cost, float) and math.isnan(cost)) or not price or cost <= 0:
        reasons.append("MISSING_COST_OR_PRICE")
        return {**out, "reasons": reasons, "status": "rejected", "margin_pct": None, "unit_price": None,
                "revenue": 0.0, "margin_value": 0.0, "discount_cost": 0.0}
    unit_price = price * (1 - discount)
    margin_pct = (unit_price - cost) / unit_price * 100 if unit_price > 0 else -100.0
    if discount * 100 > policy["max_discount_pct"] + 1e-9:
        reasons.append("DISCOUNT_ABOVE_MAX")
    if margin_pct < policy["min_margin_pct"] - 1e-9:
        reasons.append("MARGIN_BELOW_MIN")
    needed = units * (1 + policy["safety_buffer_pct"] / 100)
    if available < units:
        reasons.append("STOCK_SHORT")
        hard = True
    elif available < needed:
        reasons.append("STOCK_SHORT")
    if discount * 100 > policy["finance_review_discount_pct"] + 1e-9:
        reasons.append("NEEDS_FINANCE_REVIEW")
    if insufficient_history:
        reasons.append("INSUFFICIENT_HISTORY")
    discount_cost = units * price * discount
    if budget is not None and discount_cost > budget + 1e-9:
        reasons.append("OVER_BUDGET")
    if overlapping:
        reasons.append("OVERLAPPING_CAMPAIGN")
    if outside_window:
        reasons.append("DATE_OUTSIDE_WINDOW")
    status = "rejected" if hard or HARD.intersection(reasons) else ("flagged" if reasons else "feasible")
    return {**out, "reasons": reasons, "status": status, "margin_pct": round(margin_pct, 2),
            "unit_price": round(unit_price, 2), "revenue": round(units * unit_price, 2),
            "margin_value": round(units * (unit_price - cost), 2),
            "discount_cost": round(discount_cost, 2)}


def evaluate(cands: pd.DataFrame, elasticity: dict, policy: dict, steps=STEPS, budget: float | None = None,
             outside_window: bool = False) -> pd.DataFrame:
    """cands: cand_id, available, cost_price, selling_price, window_units, category_id, forecast_status
    (+ optional overlapping). elasticity: category_id -> float. Returns one row per candidate x step."""
    rows = []
    for c in cands.itertuples(index=False):
        e = elasticity.get(c.category_id, 1.5)
        cost = None if pd.isna(c.cost_price) else float(c.cost_price)
        price = None if pd.isna(c.selling_price) else float(c.selling_price)
        for step_id, d in enumerate(steps):
            r = check(available=float(c.available), cost=cost, price=price, baseline_units=float(c.window_units),
                      elasticity=e, discount=d, policy=policy,
                      insufficient_history=(c.forecast_status == "insufficient_history"), budget=budget,
                      overlapping=bool(getattr(c, "overlapping", False)), outside_window=outside_window)
            rows.append({"cand_id": c.cand_id, "step_id": step_id, "elasticity": e, **r})
    return pd.DataFrame(rows)
