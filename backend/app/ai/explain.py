"""Template explanations built only from stored numbers (no generated prose)."""

REASON_TEXT = {
    "STOCK_SHORT": "stock {available:.0f} does not cover {expected_units:.0f} expected units plus {buffer:.0f}% buffer",
    "MARGIN_BELOW_MIN": "margin would fall to {margin_pct:.1f}% (policy minimum {min_margin:.0f}%)",
    "DISCOUNT_ABOVE_MAX": "{discount_pct:.0f}% is above the {max_discount:.0f}% discount cap",
    "MISSING_COST_OR_PRICE": "cost or selling price is missing",
    "NEEDS_FINANCE_REVIEW": "{discount_pct:.0f}% off needs finance review (above {finance_pct:.0f}%)",
    "INSUFFICIENT_HISTORY": "less than 12 weeks of sales history, forecast is rough",
}


def explain(n: dict) -> str:
    """n: store_name, days_of_cover, available, baseline_units, window_days, discount_pct, expected_units,
    elasticity, margin_pct, min_margin, max_discount, finance_pct, buffer, reasons, status, selected."""
    cover = "no recent sales" if n["days_of_cover"] is None else f"{n['days_of_cover']:.0f} days of cover"
    parts = [f"{cover} at {n['store_name']} ({n['available']:.0f} available)",
             f"baseline {n['baseline_units']:.0f} units over {n['window_days']} days; at {n['discount_pct']:.0f}% off "
             f"expect {n['expected_units']:.0f} (elasticity {n['elasticity']:.2f})"]
    if n.get("margin_pct") is not None and "MARGIN_BELOW_MIN" not in n["reasons"]:
        parts.append(f"margin stays {n['margin_pct']:.1f}% at {n['discount_pct']:.0f}% off "
                     f"(policy {n['min_margin']:.0f}%)")
    issues = [REASON_TEXT[r].format(**n) for r in n["reasons"] if r in REASON_TEXT]
    text = "; ".join(parts)
    if issues:
        text += ". " + ("Rejected: " if n["status"] == "rejected" else "Check: ") + "; ".join(issues)
    if n.get("selected"):
        text += ". Selected within budget."
    return text + ("" if text.endswith(".") else ".")
