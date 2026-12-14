"""Customer segments: RFM + category spend share, KMeans with k = 3..8 picked by silhouette score,
names derived from each cluster's profile."""
from datetime import date

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import StandardScaler

K_RANGE = range(3, 9)
SEED = 42
SILHOUETTE_SAMPLE = 3000
VERSION = "rfm-kmeans-silhouette-1"


def build_features(lines: pd.DataFrame, ref_day: date) -> pd.DataFrame:
    """lines: customer_id, sale_id, sold_at (datetime, UTC), line_total (float), category (code).
    Returns one row per customer: recency_days, frequency, monetary, share_<category>."""
    if lines.empty:
        return pd.DataFrame()
    df = lines.copy()
    df["sold_day"] = pd.to_datetime(df["sold_at"], utc=True).dt.date
    g = df.groupby("customer_id")
    feats = pd.DataFrame({
        "recency_days": g["sold_day"].max().map(lambda d: (ref_day - d).days).clip(lower=0),
        "frequency": g["sale_id"].nunique(),
        "monetary": g["line_total"].sum(),
    })
    spend = df.pivot_table(index="customer_id", columns="category", values="line_total", aggfunc="sum",
                           fill_value=0.0)
    share = spend.div(spend.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    share.columns = [f"share_{c}" for c in share.columns]
    return feats.join(share).fillna(0.0)


def _matrix(features: pd.DataFrame) -> np.ndarray:
    X = features.copy()
    for col in ("recency_days", "frequency", "monetary"):
        X[col] = np.log1p(X[col].astype(float))
    return StandardScaler().fit_transform(X.to_numpy(dtype=float))


def cluster(features: pd.DataFrame, k_range=K_RANGE, seed: int = SEED) -> tuple[pd.Series, pd.DataFrame, dict]:
    """Fit KMeans for each k, keep the best silhouette. Returns (label per customer, profile per label, scores)."""
    Xs = _matrix(features)
    ks = [k for k in k_range if 2 <= k < len(features)] or [1]
    best, scores = None, {}
    for k in ks:
        model = KMeans(n_clusters=k, n_init=5, random_state=seed).fit(Xs)
        if k == 1:
            best = (k, model.labels_)
            break
        score = silhouette_score(Xs, model.labels_, sample_size=min(SILHOUETTE_SAMPLE, len(Xs)), random_state=seed)
        scores[k] = round(float(score), 4)
        if best is None or score > scores[best[0]]:
            best = (k, model.labels_)
    labels = pd.Series(best[1], index=features.index, name="label")
    profile = features.groupby(labels).mean()
    profile["size"] = labels.value_counts().sort_index()
    return labels, profile, {"k": best[0], "silhouette": scores}


def name_segments(profile: pd.DataFrame, category_names: dict[str, str]) -> dict[int, dict]:
    """Deterministic names from the profile: value / lapsing / frequency ranks + favourite category
    (the category whose spend share is most above the all-customer average)."""
    remaining = list(profile.index)
    base_names = {}
    rules = (("High-value regulars", "monetary", max), ("Lapsing shoppers", "recency_days", max),
             ("Frequent top-up shoppers", "frequency", max), ("Budget occasionals", "monetary", min),
             ("Recent newcomers", "frequency", min))
    for name, col, pick in rules:
        if not remaining:
            break
        lab = pick(remaining, key=lambda i: profile.at[i, col])
        base_names[lab] = name
        remaining.remove(lab)
    med_m = profile["monetary"].median()
    for lab in remaining:
        base_names[lab] = "Steady mid-spenders" if profile.at[lab, "monetary"] >= med_m else "Occasional shoppers"

    share_cols = [c for c in profile.columns if c.startswith("share_")]
    weights = profile["size"] / profile["size"].sum()
    overall = (profile[share_cols].mul(weights, axis=0)).sum()
    out = {}
    for lab in profile.index:
        lift = (profile.loc[lab, share_cols] - overall) if share_cols else pd.Series(dtype=float)
        fav = lift.idxmax().removeprefix("share_") if len(lift) else None
        label = base_names[lab] + (f" · {category_names.get(fav, fav)} fans" if fav else "")
        while label in {v["name"] for v in out.values()}:
            label += " II"
        out[int(lab)] = {
            "name": label,
            "favourite_category": fav,
            "size": int(profile.at[lab, "size"]),
            "avg_recency_days": round(float(profile.at[lab, "recency_days"]), 1),
            "avg_frequency": round(float(profile.at[lab, "frequency"]), 2),
            "avg_monetary": round(float(profile.at[lab, "monetary"]), 2),
            "category_share": {c.removeprefix("share_"): round(float(profile.at[lab, c]), 4) for c in share_cols},
        }
    return out


def store_presence(lines: pd.DataFrame, labels: pd.Series) -> pd.DataFrame:
    """Per (label, store_id): customers and share of the store's customer-linked spend."""
    df = lines.merge(labels.rename("label"), left_on="customer_id", right_index=True)
    store_total = df.groupby("store_id")["line_total"].sum()
    g = df.groupby(["label", "store_id"]).agg(customers=("customer_id", "nunique"), spend=("line_total", "sum"))
    g["sales_share"] = g["spend"] / g.index.get_level_values("store_id").map(store_total).to_numpy()
    return g.reset_index()[["label", "store_id", "customers", "sales_share"]]
