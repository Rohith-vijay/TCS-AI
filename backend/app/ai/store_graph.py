"""Store similarity graph (NetworkX). Edges: same region, weekly-sales correlation >= 0.7, or distance <= 400 km.
Edge weight = sum of the reasons' strengths. Returns nodes (degree, betweenness, community) and edges as JSON."""
import math

import networkx as nx
import numpy as np
import pandas as pd
from networkx.algorithms.community import greedy_modularity_communities

VERSION = "store-graph-1"
CORR_MIN = 0.7
NEAR_KM = 400.0


def haversine_km(a: tuple, b: tuple) -> float:
    lat1, lng1, lat2, lng2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def build(stores: pd.DataFrame, weekly: pd.DataFrame, corr_min: float = CORR_MIN, near_km: float = NEAR_KM) -> dict:
    """stores: store_id, name, code, region, lat, lng. weekly: store_id, week, units (store totals)."""
    g = nx.Graph()
    for s in stores.itertuples(index=False):
        g.add_node(str(s.store_id), name=s.name, code=s.code, region=s.region,
                   lat=None if pd.isna(s.lat) else float(s.lat), lng=None if pd.isna(s.lng) else float(s.lng))
    corr = pd.DataFrame()
    if not weekly.empty:
        mat = weekly.pivot_table(index="week", columns="store_id", values="units", aggfunc="sum").fillna(0)
        mat.columns = mat.columns.astype(str)
        if len(mat) >= 4:
            corr = mat.corr()
    ids = list(g.nodes)
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            na, nb = g.nodes[a], g.nodes[b]
            reasons, weight = [], 0.0
            if na["region"] and na["region"] == nb["region"]:
                reasons.append("same_region")
                weight += 1.0
            c = float(corr.at[a, b]) if a in corr.index and b in corr.columns else np.nan
            if np.isfinite(c) and c >= corr_min:
                reasons.append("sales_correlation")
                weight += c
            km = None
            if None not in (na["lat"], na["lng"], nb["lat"], nb["lng"]):
                km = haversine_km((na["lat"], na["lng"]), (nb["lat"], nb["lng"]))
                if km <= near_km:
                    reasons.append("nearby")
                    weight += 1 - km / near_km
            if reasons:
                g.add_edge(a, b, weight=round(weight, 4), reasons=reasons,
                           correlation=None if not np.isfinite(c) else round(c, 3),
                           distance_km=None if km is None else round(km, 1))
    betweenness = nx.betweenness_centrality(g, weight=None) if g.number_of_edges() else {n: 0.0 for n in g}
    communities = list(greedy_modularity_communities(g, weight="weight")) if g.number_of_edges() else [
        {n} for n in g]
    community = {n: i for i, members in enumerate(communities) for n in members}
    nodes = [{"id": n, **d, "degree": g.degree(n), "weighted_degree": round(g.degree(n, weight="weight"), 3),
              "betweenness": round(betweenness[n], 4), "community": community.get(n, 0)} for n, d in g.nodes(data=True)]
    edges = [{"source": a, "target": b, **d} for a, b, d in g.edges(data=True)]
    return {"version": VERSION, "nodes": nodes, "edges": edges, "communities": len(communities),
            "density": round(nx.density(g), 4) if len(g) > 1 else 0.0, "value_kind": "estimate"}
