"""Choose at most one discount step per candidate with OR-Tools CP-SAT.

x[o] in {0,1} for each non-rejected option o = (candidate, step)
  sum_{o in candidate} x[o] <= 1
  sum_o discount_cost[o] * x[o] <= budget
  sum_{o in (store, product)} expected_units[o] * x[o] <= available(store, product)
maximize units (clear_excess) | revenue (grow_revenue) | margin (protect_margin)
"""
import math

import pandas as pd
from ortools.sat.python import cp_model

OBJECTIVE_COLUMN = {"clear_excess": "expected_units", "grow_revenue": "revenue", "protect_margin": "margin_value"}


def optimize(options: pd.DataFrame, objective: str, budget: float, time_limit_s: float = 5.0) -> dict:
    """options: cand_id, step_id, status, key (store, product), available, expected_units, revenue,
    margin_value, discount_cost. Returns {"selected": set[(cand_id, step_id)], "status": str,
    "objective_value": float, "discount_cost": float}."""
    usable = options[options["status"] != "rejected"].reset_index(drop=True)
    if usable.empty:
        return {"selected": set(), "status": "NO_FEASIBLE_OPTIONS", "objective_value": 0.0, "discount_cost": 0.0}
    col = OBJECTIVE_COLUMN[objective]
    m = cp_model.CpModel()
    x = [m.NewBoolVar(f"x{i}") for i in range(len(usable))]
    cost_c = [int(math.ceil(v * 100)) for v in usable["discount_cost"]]      # paise, rounded up: never over
    units_m = [int(math.ceil(v * 1000)) for v in usable["expected_units"]]   # milli-units, rounded up
    value = [int(round(v * 100)) for v in usable[col]]

    for _, idx in usable.groupby("cand_id").groups.items():
        m.Add(sum(x[i] for i in idx) <= 1)
    m.Add(sum(c * x[i] for i, c in enumerate(cost_c)) <= int(math.floor(budget * 100)))
    for _, idx in usable.groupby("key").groups.items():
        cap = int(math.floor(float(usable.loc[idx[0], "available"]) * 1000))
        m.Add(sum(units_m[i] * x[i] for i in idx) <= cap)
    m.Maximize(sum(v * x[i] for i, v in enumerate(value)))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit_s
    solver.parameters.num_search_workers = 8
    solver.parameters.random_seed = 42
    solver.parameters.relative_gap_limit = 0.005  # within 0.5% of optimal is good enough for planning
    status = solver.Solve(m)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return {"selected": set(), "status": solver.StatusName(status), "objective_value": 0.0, "discount_cost": 0.0}
    chosen = [i for i in range(len(usable)) if solver.Value(x[i])]
    sel = usable.loc[chosen]
    return {
        "selected": set(zip(sel["cand_id"], sel["step_id"])),
        "status": solver.StatusName(status),
        "objective_value": float(sel[col].sum()),
        "discount_cost": float(sel["discount_cost"].sum()),
    }
