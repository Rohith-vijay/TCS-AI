"""Basket affinity per customer segment: frequent itemsets (FP-growth) + association rules over categories/products.
Only segments with >= MIN_CUSTOMERS customers are mined."""
import pandas as pd
from mlxtend.frequent_patterns import association_rules, fpgrowth
from mlxtend.preprocessing import TransactionEncoder

VERSION = "fpgrowth-rules-1"
MIN_SUPPORT = 0.01
MIN_CUSTOMERS = 50
MIN_LIFT = 1.05
MAX_RULES = 25


def rules_for(baskets: list[list[str]], min_support: float = MIN_SUPPORT) -> list[dict]:
    """baskets: list of item lists (one per transaction). Returns rules sorted by lift, then confidence."""
    baskets = [sorted(set(b)) for b in baskets if len(set(b)) >= 1]
    if len(baskets) < 10:
        return []
    enc = TransactionEncoder()
    onehot = pd.DataFrame(enc.fit(baskets).transform(baskets), columns=enc.columns_)
    items = fpgrowth(onehot, min_support=min_support, use_colnames=True, max_len=3)
    if items.empty or (items["itemsets"].map(len) > 1).sum() == 0:
        return []
    rules = association_rules(items, num_itemsets=len(onehot), metric="lift", min_threshold=MIN_LIFT)
    if rules.empty:
        return []
    rules = rules.sort_values(["lift", "confidence"], ascending=False).head(MAX_RULES)
    return [{"antecedents": sorted(r.antecedents), "consequents": sorted(r.consequents),
             "support": round(float(r.support), 4), "confidence": round(float(r.confidence), 4),
             "lift": round(float(r.lift), 3), "value_kind": "estimate"} for r in rules.itertuples()]


def by_segment(lines: pd.DataFrame, labels: pd.Series, min_customers: int = MIN_CUSTOMERS,
               min_support: float = MIN_SUPPORT) -> dict:
    """lines: sale_id, customer_id, item. labels: customer_id -> segment key.
    Returns {segment: {"customers", "baskets", "rules" | "skipped"}}."""
    df = lines.assign(segment=lines["customer_id"].map(labels)).dropna(subset=["segment"])
    out = {}
    for seg, g in df.groupby("segment"):
        n_cust = int(g["customer_id"].nunique())
        baskets = g.groupby("sale_id")["item"].apply(list).tolist()
        if n_cust < min_customers:
            out[seg] = {"customers": n_cust, "baskets": len(baskets), "rules": [], "skipped": "too_few_customers"}
            continue
        out[seg] = {"customers": n_cust, "baskets": len(baskets), "rules": rules_for(baskets, min_support)}
    return out
