"""Deterministic synthetic demo data (seed 42). Every sales row is synthetic.

    cd backend
    python scripts/seed_demo.py --reset      (password: $DEMO_PASSWORD, default demo123)

Org 1 "Demo Retail": 3 regions, 12 stores (real Indian city coordinates), 8 categories, 300 products,
5,000 customers, 104 weeks of daily sales (weekly pattern, Oct-Nov festive peak, Jan-Feb end-of-season
dip, summer lift for cold categories), 20 past promotions with true elasticity-driven lift.
Planted problems: 3% products without cost, ~6% inventory stale > 7 days, slow movers with 90+ days of
cover, stockout days on popular items (units 0, was_out_of_stock).
Org 2 "Other Retail" is tiny and exists only for tenant-isolation demos.

SalesDaily covers the whole history; raw transactions (Sale/SaleItem) cover the last 28 days and are
consistent with SalesDaily for those days. The same data is written to data/demo/*.csv.
"""
import argparse
import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # allow `python scripts/seed_demo.py`
import csv
import math
import os
import random
import sys
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import sqlalchemy as sa

SEED = 42
TZ = "Asia/Kolkata"
DEMO_SLUG, OTHER_SLUG = "demo-retail", "other-retail"
CSV_DIR = Path(__file__).resolve().parents[2] / "data" / "demo"
TXN_WINDOW_DAYS = 28
ROLES = ("admin", "marketing", "inventory", "finance", "store", "analyst")

REGIONS = [("NORTH", "North"), ("WEST", "West"), ("SOUTH", "South")]
STORES = [  # code, name, region, lat, lng, size factor
    ("DEL-01", "Delhi Connaught Place", "NORTH", 28.6315, 77.2167, 1.5),
    ("JAI-01", "Jaipur MI Road", "NORTH", 26.9157, 75.8094, 0.8),
    ("LKO-01", "Lucknow Hazratganj", "NORTH", 26.8500, 80.9462, 0.8),
    ("CHD-01", "Chandigarh Sector 17", "NORTH", 30.7398, 76.7827, 0.7),
    ("MUM-01", "Mumbai Bandra", "WEST", 19.0596, 72.8295, 1.6),
    ("PUN-01", "Pune FC Road", "WEST", 18.5236, 73.8478, 1.0),
    ("AMD-01", "Ahmedabad CG Road", "WEST", 23.0300, 72.5600, 0.9),
    ("BLR-01", "Bengaluru Indiranagar", "SOUTH", 12.9784, 77.6408, 1.4),
    ("CHN-01", "Chennai T Nagar", "SOUTH", 13.0418, 80.2341, 1.2),
    ("HYD-01", "Hyderabad Banjara Hills", "SOUTH", 17.4126, 78.4482, 1.1),
    ("COK-01", "Kochi MG Road", "SOUTH", 9.9658, 76.2846, 0.6),
    ("CBE-01", "Coimbatore RS Puram", "SOUTH", 11.0089, 76.9506, 0.6),
]
CATEGORIES = [  # code, name, price range (INR), promo elasticity, summer boost, festive extra, nouns, sizes
    ("BEV", "Beverages", (20, 120), 2.2, 0.35, 0.0,
     ["Cola", "Lemon Soda", "Mango Drink", "Orange Juice", "Iced Tea", "Coconut Water", "Energy Drink", "Water"],
     ["250ml", "500ml", "1L", "2L"]),
    ("SNK", "Snacks", (10, 80), 2.0, 0.0, 0.2,
     ["Potato Chips", "Nachos", "Masala Peanuts", "Bhujia", "Cookies", "Crackers", "Popcorn", "Banana Chips"],
     ["50g", "100g", "200g"]),
    ("DRY", "Dairy", (25, 450), 0.8, 0.1, 0.1,
     ["Milk", "Curd", "Paneer", "Butter", "Cheese Slices", "Ghee", "Lassi"], ["200g", "500g", "1kg"]),
    ("PER", "Personal Care", (40, 600), 1.4, 0.0, 0.1,
     ["Shampoo", "Soap", "Toothpaste", "Face Wash", "Body Lotion", "Hair Oil", "Deodorant"],
     ["100ml", "200ml", "400ml"]),
    ("HOM", "Home Care", (30, 500), 1.3, 0.0, 0.3,
     ["Detergent", "Dishwash Gel", "Floor Cleaner", "Toilet Cleaner", "Glass Cleaner"], ["500ml", "1L", "2kg"]),
    ("STP", "Staples", (40, 900), 0.7, 0.0, 0.2,
     ["Basmati Rice", "Atta", "Toor Dal", "Sugar", "Sunflower Oil", "Salt", "Poha"], ["1kg", "5kg", "10kg"]),
    ("FRZ", "Frozen", (60, 400), 1.6, 0.45, 0.0,
     ["Ice Cream Tub", "Frozen Peas", "Veg Nuggets", "Kulfi", "Frozen Paratha"], ["300g", "500g", "1kg"]),
    ("CNF", "Confectionery", (5, 250), 1.8, 0.0, 0.6,
     ["Chocolate Bar", "Toffee", "Kaju Katli", "Sweets Gift Box", "Gummies"], ["20g", "100g", "250g", "500g"]),
]
BRANDS = ["Sunrise", "Desi", "Amrut", "Nova", "Green Leaf", "Royal", "Swaad", "Fresh Farm", "Kesar", "Utsav"]
WEEKLY = np.array([0.88, 0.85, 0.90, 0.95, 1.08, 1.25, 1.15])  # Mon..Sun


class Ids:
    """Deterministic UUIDs."""

    def __init__(self, seed: int):
        self.r = random.Random(seed)

    def __call__(self) -> uuid.UUID:
        return uuid.UUID(int=self.r.getrandbits(128), version=4)


def dec(x: float) -> Decimal:
    return Decimal(f"{x:.2f}")


# ---------------------------------------------------------------- generation (pure, no DB)

def generate(end: date, weeks: int, n_products: int, n_customers: int, seed: int = SEED) -> dict:
    rng = np.random.default_rng(seed)
    ids = Ids(seed)
    days = pd.date_range(end - timedelta(days=weeks * 7 - 1), end, freq="D")
    D = len(days)
    t0 = time.perf_counter()

    # products
    products = []
    for i in range(n_products):
        c = i % len(CATEGORIES)
        code, _, (lo, hi), *_rest, nouns, sizes = CATEGORIES[c]
        price = float(round(np.exp(rng.uniform(np.log(lo), np.log(hi)))))  # whole rupees
        n = sum(1 for p in products if p["cat"] == c) + 1
        products.append({
            "id": ids(), "cat": c, "sku": f"{code}-{n:03d}",
            "name": f"{BRANDS[int(rng.integers(len(BRANDS)))]} {nouns[int(rng.integers(len(nouns)))]} "
                    f"{sizes[int(rng.integers(len(sizes)))]}",
            "price": max(price, 5.0), "margin": float(rng.uniform(0.18, 0.38)),
            "pop": float(rng.lognormal(0.0, 1.0)),
        })
    for p in products:
        p["cost"] = round(p["price"] * (1 - p["margin"]), 2)
    pops = np.array([p["pop"] for p in products])
    order = np.argsort(-pops)
    popular = set(order[: max(3, n_products // 12)].tolist())
    slow = [int(i) for i in order[-max(3, n_products // 50):]]
    n_missing = max(1, round(n_products * 0.03))
    missing_cost = set(int(i) for i in rng.choice(sorted(set(range(n_products)) - popular - set(slow)),
                                                  n_missing, replace=False))
    for i in slow:
        products[i]["pop"] = 0.02
    for i in missing_cost:
        products[i]["cost"] = None

    # series = (store, product) carried; popular + slow everywhere, others 75%
    size = np.array([s[5] for s in STORES])
    series = [(s, p) for s in range(len(STORES)) for p in range(n_products)
              if p in popular or p in slow or rng.random() < 0.7]
    S = len(series)
    s_store = np.array([s for s, _ in series])
    s_prod = np.array([p for _, p in series])
    s_cat = np.array([products[p]["cat"] for p in s_prod])

    # demand
    doy = days.dayofyear.to_numpy()
    tday = np.arange(D)
    festive = np.exp(-(((doy - 305) / 22.0) ** 2))      # Oct-Nov, peak ~1 Nov
    dip = np.exp(-(((doy - 45) / 18.0) ** 2))           # mid-Jan to early Mar
    summer = np.exp(-(((doy - 135) / 30.0) ** 2))       # May
    season = np.stack([(1 + (0.55 + c[5]) * festive - 0.22 * dip + c[4] * summer) for c in CATEGORIES])
    prod_pop = np.array([p["pop"] for p in products])  # slow movers already damped
    base = 0.9 * prod_pop[s_prod] * size[s_store]  # median ~1 unit/day: many zero days, like real stores
    mean = (base[:, None] * WEEKLY[days.dayofweek.to_numpy()][None, :] * season[s_cat]
            * (1 + 0.06 * tday / 365.0)[None, :])
    discount = np.zeros((S, D), dtype=np.float32)
    lift = np.ones((S, D), dtype=np.float32)

    # 20 past promotions (ended at least a week ago)
    series_index = {k: i for i, k in enumerate(series)}
    promos = []
    for k in range(20):
        c = int(rng.integers(len(CATEGORIES)))
        dur = int(rng.integers(7, 15))
        lo_d = min(30, D // 3)
        start = int(rng.integers(lo_d, max(lo_d + 1, D - 7 - dur)))
        dur = min(dur, D - start)  # short histories (tests): keep the promo inside the range
        d = float(rng.choice([0.10, 0.15, 0.20, 0.25, 0.30, 0.35, 0.40]))
        e = CATEGORIES[c][3]
        cat_products = [i for i, p in enumerate(products) if p["cat"] == c and i not in missing_cost]
        prods = rng.choice(cat_products, min(len(cat_products), int(rng.integers(6, 13))), replace=False)
        stores = rng.choice(len(STORES), int(rng.integers(5, 10)), replace=False)
        rows = [series_index[(int(s), int(p))] for s in stores for p in prods if (int(s), int(p)) in series_index]
        true_lift = (1 - d) ** (-e)
        noise = rng.uniform(0.9, 1.1, size=len(rows))
        for r, nz in zip(rows, noise):
            discount[r, start:start + dur] = d
            lift[r, start:start + dur] = true_lift * nz
        promos.append({"id": ids(), "name": f"Promo {k + 1:02d}: {CATEGORIES[c][1]} {int(d * 100)}% off",
                       "cat": c, "start": start, "end": start + dur - 1, "discount": d, "elasticity": e,
                       "true_lift": true_lift, "series": rows, "products": [int(p) for p in prods],
                       "stores": [int(s) for s in stores]})

    units = rng.poisson(mean * lift).astype(np.int32)

    # stockouts on popular items: units forced to 0 while stock was 0
    oos = np.zeros((S, D), dtype=bool)
    pop_series = [i for i, (_, p) in enumerate(series) if p in popular]
    episodes = []
    n_eps = max(10, len(pop_series) // 2)
    for k in range(n_eps):
        r = int(rng.choice(pop_series))
        length = int(rng.integers(2, 7))
        # a quarter of episodes in the transaction window so imports reproduce them
        lo_d = D - TXN_WINDOW_DAYS if k % 4 == 0 else 0
        start = int(rng.integers(lo_d, D - length + 1))
        oos[r, start:start + length] = True
        episodes.append((r, start, start + length - 1))
    units[oos] = 0
    gen_seconds = time.perf_counter() - t0

    # observed lift for ground truth: promo-period mean / same series mean over 28 days before
    for pr in promos:
        rows, a, b = pr["series"], pr["start"], pr["end"]
        before = units[rows, max(0, a - 28):a][~oos[rows, max(0, a - 28):a]].mean()
        during = units[rows, a:b + 1][~oos[rows, a:b + 1]].mean()
        pr["observed_lift"] = float(during / before) if before else float("nan")

    return {"days": days, "products": products, "series": series, "units": units, "discount": discount,
            "oos": oos, "promos": promos, "episodes": episodes, "popular": popular, "slow": slow,
            "missing_cost": missing_cost, "mean": mean, "rng": rng, "ids": ids, "n_customers": n_customers,
            "gen_seconds": gen_seconds}


# ---------------------------------------------------------------- DB helpers

def _bulk(table, rows, batch=20000):
    """Fast portable bulk insert: apply each column's bind processor once per value, then a plain
    DBAPI executemany (SQLAlchemy's per-row executemany path is ~10x slower for 1M+ rows)."""
    if rows:
        _bulk_columns(table, {c: [r[c] for r in rows] for c in rows[0]}, batch)


def _bulk_columns(table, data: dict[str, list], batch=20000):
    from app.extensions import db
    cols = list(data)
    n = len(data[cols[0]]) if cols else 0
    if not n:
        return
    conn = db.session.connection()
    dialect = conn.dialect
    ph = "?" if dialect.paramstyle == "qmark" else "%s"
    quote = dialect.identifier_preparer.quote
    sql = (f"INSERT INTO {quote(table.name)} ({', '.join(quote(c) for c in cols)}) "
           f"VALUES ({', '.join([ph] * len(cols))})")
    processed = []
    for c in cols:
        proc = table.c[c].type._cached_bind_processor(dialect)
        vals = data[c]
        if proc is not None:
            cache: dict = {}

            def conv(v, proc=proc, cache=cache):
                if v is None:
                    return None
                try:
                    return cache[v]
                except KeyError:
                    out = cache[v] = proc(v)
                    return out
                except TypeError:  # unhashable (JSON dicts)
                    return proc(v)
            vals = [conv(v) for v in vals]
        processed.append(vals)
    rows = list(zip(*processed))
    if dialect.name == "postgresql":  # COPY is the fastest bulk path on Postgres
        cur = conn.connection.driver_connection.cursor()
        with cur.copy(f"COPY {quote(table.name)} ({', '.join(quote(c) for c in cols)}) FROM STDIN") as cp:
            for row in rows:
                cp.write_row(row)
        return
    for i in range(0, n, batch):
        conn.exec_driver_sql(sql, rows[i:i + batch])


def reset(slugs=(DEMO_SLUG, OTHER_SLUG)) -> None:
    from app.extensions import db
    from app.organizations.models import Organization
    from app.products.models import Category

    org_ids = list(db.session.scalars(sa.select(Organization.id).where(Organization.slug.in_(slugs))))
    if not org_ids:
        return
    db.session.execute(sa.update(Category).where(Category.organization_id.in_(org_ids)).values(parent_id=None))
    for table in reversed(db.metadata.sorted_tables):
        if "organization_id" in table.c:
            db.session.execute(table.delete().where(table.c.organization_id.in_(org_ids)))
    db.session.execute(sa.delete(Organization).where(Organization.id.in_(org_ids)))
    db.session.commit()


def _users(org_id, roles, domain, password, ids, store_ids_for_store_role, now):
    from app.auth.models import User, UserStore
    from app.auth.services import hash_password

    pw = hash_password(password)
    users, links = {}, []
    for role in roles:
        uid = ids()
        users[role] = {"id": uid, "organization_id": org_id, "email": f"{role}@{domain}", "password_hash": pw,
                       "full_name": f"Demo {role.title()}", "role": role, "is_active": True,
                       "failed_login_count": 0, "created_at": now, "updated_at": now}
        if role == "store":
            links += [{"id": ids(), "organization_id": org_id, "user_id": uid, "store_id": s,
                       "created_at": now, "updated_at": now} for s in store_ids_for_store_role]
    _bulk(User.__table__, list(users.values()))
    _bulk(UserStore.__table__, links)
    return {r: u["id"] for r, u in users.items()}


# ---------------------------------------------------------------- write

def seed(password: str, end: date | None = None, weeks: int = 104, n_products: int = 300,
         n_customers: int = 5000, csv_dir: Path | None = CSV_DIR, do_reset: bool = False) -> dict:
    from app.campaigns.models import Campaign, CampaignApproval, CampaignItem, PolicyConfig
    from app.common import audit
    from app.customers.models import Customer
    from app.extensions import db
    from app.inventory.models import Inventory, StockMovement
    from app.organizations.models import Organization, Region, Store
    from app.products.models import Category, Product
    from app.sales.models import Sale, SaleItem, SalesDaily

    timings = {}
    t_start = time.perf_counter()
    if db.session.get_bind().dialect.name == "sqlite":
        # random UUID keys thrash SQLite's default 2 MB page cache: 256 MB makes bulk inserts ~5x faster
        db.session.connection().exec_driver_sql("PRAGMA cache_size=-262144")
    if do_reset:
        reset()
    if db.session.scalar(sa.select(Organization.id).where(Organization.slug.in_([DEMO_SLUG, OTHER_SLUG]))):
        raise SystemExit("Demo orgs already exist. Re-run with --reset to replace them.")

    tz = ZoneInfo(TZ)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    end = end or (datetime.now(tz).date() - timedelta(days=1))
    g = generate(end, weeks, n_products, n_customers)
    rng, ids, days = g["rng"], g["ids"], g["days"]
    D = len(days)
    timings["generate"] = g["gen_seconds"]

    t = time.perf_counter()
    org_id = ids()
    db.session.execute(Organization.__table__.insert(), [
        {"id": org_id, "name": "Demo Retail", "slug": DEMO_SLUG, "is_active": True, "created_at": now,
         "updated_at": now}])
    region_ids = {code: ids() for code, _ in REGIONS}
    _bulk(Region.__table__, [{"id": region_ids[c], "organization_id": org_id, "code": c, "name": n,
                              "created_at": now, "updated_at": now} for c, n in REGIONS])
    store_ids = [ids() for _ in STORES]
    _bulk(Store.__table__, [{"id": store_ids[i], "organization_id": org_id, "region_id": region_ids[s[2]],
                             "code": s[0], "name": s[1], "lat": Decimal(str(s[3])), "lng": Decimal(str(s[4])),
                             "timezone": TZ, "is_active": True, "created_at": now, "updated_at": now}
                            for i, s in enumerate(STORES)])
    users = _users(org_id, ROLES, "demo-retail.example", password, ids,
                   [store_ids[7], store_ids[8]], now)  # store user: BLR-01, CHN-01
    cat_ids = [ids() for _ in CATEGORIES]
    _bulk(Category.__table__, [{"id": cat_ids[i], "organization_id": org_id, "parent_id": None, "code": c[0],
                                "name": c[1], "created_at": now, "updated_at": now}
                               for i, c in enumerate(CATEGORIES)])
    products = g["products"]
    _bulk(Product.__table__, [{"id": p["id"], "organization_id": org_id, "sku": p["sku"], "name": p["name"],
                               "category_id": cat_ids[p["cat"]],
                               "cost_price": None if p["cost"] is None else dec(p["cost"]),
                               "selling_price": dec(p["price"]), "status": "active",
                               "created_at": now, "updated_at": now} for p in products])
    _bulk(PolicyConfig.__table__, [{
        "id": ids(), "organization_id": org_id, "scope": "org", "category_id": None, "product_id": None,
        "scope_key": "org", "version": 1, "is_current": True, "min_margin_pct": dec(10),
        "max_discount_pct": dec(40), "safety_buffer_pct": dec(15), "finance_review_discount_pct": dec(20),
        "finance_review_budget": dec(500000), "created_by": users["admin"], "created_at": now, "updated_at": now}])

    # customers
    weights = np.array([s[5] for s in STORES]) / sum(s[5] for s in STORES)
    cust_store = rng.choice(len(STORES), n_customers, p=weights)
    customers = [{
        "id": ids(), "organization_id": org_id, "external_ref": f"LOY-{i + 1:06d}",
        "marketing_consent": bool(rng.random() < 0.65), "consent_updated_at": now,
        "home_store_id": store_ids[int(cust_store[i])],
        "attributes": {"age_band": ["18-24", "25-34", "35-44", "45-54", "55+"][int(rng.integers(5))],
                       "loyalty_tier": str(rng.choice(["none", "silver", "gold", "platinum"],
                                                       p=[0.5, 0.3, 0.15, 0.05])),
                       "preferred_channel": str(rng.choice(["store", "online", "both"], p=[0.6, 0.15, 0.25]))},
        "created_at": now, "updated_at": now} for i in range(n_customers)]
    _bulk(Customer.__table__, customers)
    by_store_customers = {s: np.flatnonzero(cust_store == s) for s in range(len(STORES))}
    timings["master_data"] = time.perf_counter() - t

    # ---------- daily sales ----------
    t = time.perf_counter()
    units, disc, oos, series = g["units"], g["discount"], g["oos"], g["series"]
    s_idx, d_idx = np.nonzero((units > 0) | oos)
    s_store = np.array([s for s, _ in series])
    s_prod = np.array([p for _, p in series])
    price = np.array([p["price"] for p in products])
    daily = pd.DataFrame({"s": s_idx, "d": d_idx, "store": s_store[s_idx], "product": s_prod[s_idx],
                          "units": units[s_idx, d_idx], "discount": disc[s_idx, d_idx].astype(float),
                          "oos": oos[s_idx, d_idx]})
    daily["gross"] = daily["units"] * price[daily["product"].to_numpy()]
    daily["disc_amt"] = (daily["gross"] * daily["discount"]).round(2)
    daily["revenue"] = (daily["gross"] - daily["disc_amt"]).round(2)

    # raw transactions for the last 28 days, consistent with daily rows
    win = daily[(daily["d"] >= D - TXN_WINDOW_DAYS) & (daily["units"] > 0)]
    lines = []
    for row in win.itertuples(index=False):
        left, unit_price = int(row.units), float(price[row.product])
        while left > 0:
            q = min(left, int(rng.integers(1, 4)))
            left -= q
            d_amt = round(q * unit_price * row.discount, 2)
            lines.append((row.store, row.d, row.product, q, unit_price, d_amt, round(q * unit_price - d_amt, 2)))
    lines_df = pd.DataFrame(lines, columns=["store", "d", "product", "qty", "unit_price", "disc_amt", "line_total"])
    # make daily revenue/discount match line-level rounding for the window
    agg = lines_df.assign(gross=lines_df["qty"] * lines_df["unit_price"]).groupby(
        ["store", "d", "product"], as_index=False)[["gross", "disc_amt", "line_total"]].sum()
    daily = daily.merge(agg.rename(columns={"gross": "g2", "disc_amt": "da2", "line_total": "lt2"}),
                        on=["store", "d", "product"], how="left")
    has = daily["lt2"].notna()
    daily.loc[has, "revenue"] = daily.loc[has, "lt2"].round(2)
    daily.loc[has, "disc_amt"] = daily.loc[has, "da2"].round(2)
    daily.loc[has, "gross"] = daily.loc[has, "g2"]
    daily["discount_pct"] = np.where(daily["gross"] > 0, daily["disc_amt"] / daily["gross"] * 100, 0.0)

    day_dates = [d.date() for d in days]
    n = len(daily)
    prod_ids = [p["id"] for p in products]
    # insert in index order (store_id, product_id, day) with ascending ids: B-tree appends instead of
    # random page writes (~4x faster on SQLite, helps Postgres too)
    daily["sk"] = [store_ids[i].hex for i in daily["store"].tolist()]
    daily["pk"] = [prod_ids[i].hex for i in daily["product"].tolist()]
    daily = daily.sort_values(["sk", "pk", "d"], kind="stable").reset_index(drop=True)
    _bulk_columns(SalesDaily.__table__, {
        "id": sorted(ids() for _ in range(n)), "organization_id": [org_id] * n,
        "store_id": [store_ids[i] for i in daily["store"].tolist()],
        "product_id": [prod_ids[i] for i in daily["product"].tolist()],
        "day": [day_dates[i] for i in daily["d"].tolist()], "units": daily["units"].astype(int).tolist(),
        "revenue": [Decimal(s) for s in daily["revenue"].map("{:.2f}".format)],
        "is_promo": (daily["disc_amt"] > 0).tolist(),
        "discount_pct": [Decimal(s) for s in daily["discount_pct"].map("{:.2f}".format)],
        "was_out_of_stock": daily["oos"].astype(bool).tolist(), "value_kind": ["synthetic"] * n,
        "created_at": [now] * n, "updated_at": [now] * n})
    timings["sales_daily"] = time.perf_counter() - t

    # transactions: group each store-day's lines into baskets of 1-5 lines
    t = time.perf_counter()
    sales_rows, item_rows, csv_sales = [], [], []
    lines_df = lines_df.sample(frac=1.0, random_state=SEED).sort_values(["store", "d"], kind="stable")
    for (st, d), grp in lines_df.groupby(["store", "d"], sort=True):
        recs = grp.to_records(index=False)
        i, n = 0, 0
        local_day = datetime.combine(day_dates[d], datetime.min.time(), tzinfo=tz)
        while i < len(recs):
            k = int(rng.integers(1, 6))
            basket = recs[i:i + k]
            i += k
            n += 1
            sale_id = ids()
            txn = f"{STORES[st][0]}-{day_dates[d]:%Y%m%d}-{n:05d}"
            sold_local = local_day + timedelta(seconds=int(rng.integers(9 * 3600, 21 * 3600)))
            sold_at = sold_local.astimezone(timezone.utc)
            pool = by_store_customers[st]
            cust = int(rng.choice(pool)) if len(pool) and rng.random() < 0.6 else None
            total = round(float(sum(b["line_total"] for b in basket)), 2)
            dsum = round(float(sum(b["disc_amt"] for b in basket)), 2)
            sales_rows.append({"id": sale_id, "organization_id": org_id, "store_id": store_ids[st],
                               "customer_id": None if cust is None else customers[cust]["id"],
                               "external_txn_id": txn, "sold_at": sold_at, "total_amount": dec(total),
                               "discount_amount": dec(dsum), "is_synthetic": True, "import_job_id": None,
                               "created_at": now, "updated_at": now})
            for b in basket:
                item_rows.append({"id": ids(), "organization_id": org_id, "sale_id": sale_id,
                                  "product_id": products[int(b["product"])]["id"], "quantity": int(b["qty"]),
                                  "unit_price": dec(b["unit_price"]), "discount_amount": dec(b["disc_amt"]),
                                  "line_total": dec(b["line_total"]), "created_at": now, "updated_at": now})
                csv_sales.append([txn, STORES[st][0], sold_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                  products[int(b["product"])]["sku"], int(b["qty"]), f"{b['unit_price']:.2f}",
                                  f"{b['disc_amt']:.2f}", "" if cust is None else customers[cust]["external_ref"],
                                  "true"])
    _bulk(Sale.__table__, sales_rows)
    _bulk(SaleItem.__table__, item_rows)
    timings["transactions"] = time.perf_counter() - t

    # ---------- inventory + movements ----------
    t = time.perf_counter()
    recent = units[:, D - TXN_WINDOW_DAYS:].mean(axis=1)
    slow, inv_rows, moves, csv_inv = set(g["slow"]), [], [], []
    stale_rows = 0
    ended_oos = {r for r, a, b in g["episodes"] if b == D - 1}
    for r, (st, p) in enumerate(series):
        avg = max(float(recent[r]), 0.05)
        if p in slow:
            on_hand = int(max(30, math.ceil(avg * rng.uniform(120, 200))))
        elif r in ended_oos:
            on_hand = 0
        else:
            on_hand = int(math.ceil(avg * rng.uniform(10, 45)))
        reorder = int(math.ceil(avg * 7))
        stale = rng.random() < 0.06
        stale_rows += stale
        updated = now - (timedelta(days=float(rng.uniform(8, 40))) if stale else
                         timedelta(hours=float(rng.uniform(1, 48))))
        inv_id = ids()
        inv_rows.append({"id": inv_id, "organization_id": org_id, "store_id": store_ids[st],
                         "product_id": products[p]["id"], "on_hand": on_hand, "reserved": 0, "reorder_level": reorder,
                         "created_at": now - timedelta(days=weeks * 7), "updated_at": updated})
        moves.append(_move(ids, org_id, store_ids[st], products[p]["id"], 0, "adjustment", on_hand, updated,
                           "seed count", users["inventory"], now))
        csv_inv.append([STORES[st][0], products[p]["sku"], on_hand, reorder])
    for r, a, b in g["episodes"]:
        st, p = series[r]
        start = datetime.combine(day_dates[a], datetime.min.time(), tzinfo=tz) + timedelta(seconds=1)
        restock = datetime.combine(day_dates[b], datetime.min.time(), tzinfo=tz) + timedelta(hours=23, minutes=59)
        moves.append(_move(ids, org_id, store_ids[st], products[p]["id"], 0, "sale", 0,
                           start.astimezone(timezone.utc), "stock ran out", None, now))
        if b < D - 1:
            moves.append(_move(ids, org_id, store_ids[st], products[p]["id"], 0, "receipt",
                               int(max(10, math.ceil(g["mean"][r].mean() * 14))), restock.astimezone(timezone.utc),
                               "replenishment", users["inventory"], now))
    _bulk(Inventory.__table__, inv_rows)
    _bulk(StockMovement.__table__, moves)
    timings["inventory"] = time.perf_counter() - t

    # ---------- past promotions as completed campaigns ----------
    camp_rows, item_rows2, approvals, csv_promos = [], [], [], []
    for pr in g["promos"]:
        a, b = day_dates[pr["start"]], day_dates[pr["end"]]
        holdout = [STORES[s][0] for s in range(len(STORES)) if s not in pr["stores"]]
        promo_units = int(units[pr["series"], pr["start"]:pr["end"] + 1].sum())
        budget = round(sum(units[r, pr["start"]:pr["end"] + 1].sum() * price[series[r][1]] * pr["discount"]
                           for r in pr["series"]), 2)
        camp_rows.append({"id": pr["id"], "organization_id": org_id, "name": pr["name"], "status": "completed",
                          "start_date": a, "end_date": b, "budget": dec(budget),
                          "needs_finance_review": pr["discount"] >= 0.30,
                          "control_group": {"method": "holdout_stores", "store_codes": holdout},
                          "required_reviews": ["inventory"] + (["finance"] if pr["discount"] >= 0.30 else []),
                          "created_by": users["marketing"], "created_at": now, "updated_at": now})
        for r in pr["series"]:
            st, p = series[r]
            item_rows2.append({"id": ids(), "organization_id": org_id, "campaign_id": pr["id"],
                               "recommendation_id": None, "product_id": products[p]["id"], "store_id": store_ids[st],
                               "segment_id": None, "discount_pct": dec(pr["discount"] * 100), "reserved_qty": 0,
                               "expected_revenue": None, "expected_margin": None, "value_kind": "synthetic",
                               "created_at": now, "updated_at": now})
        decided = datetime.combine(a - timedelta(days=3), datetime.min.time(), tzinfo=timezone.utc)
        stages = [("marketing", users["marketing"])] + (
            [("finance", users["finance"])] if pr["discount"] >= 0.30 else [])
        approvals += [{"id": ids(), "organization_id": org_id, "campaign_id": pr["id"], "approver_user_id": u,
                       "stage": stage, "decision": "approved", "comment": None, "decided_at": decided,
                       "created_at": now, "updated_at": now} for stage, u in stages]
        csv_promos.append([pr["name"], CATEGORIES[pr["cat"]][0], a.isoformat(), b.isoformat(),
                           f"{pr['discount'] * 100:.0f}", len(pr["products"]), len(pr["stores"]),
                           f"{pr['elasticity']:.2f}", f"{pr['true_lift']:.3f}", f"{pr['observed_lift']:.3f}",
                           promo_units])
    _bulk(Campaign.__table__, camp_rows)
    _bulk(CampaignItem.__table__, item_rows2)
    _bulk(CampaignApproval.__table__, approvals)

    _seed_other_org(ids, now, password)
    db.session.flush()
    audit.log("seed.demo", entity_type="organizations", entity_id=org_id, org_id=org_id, actor_id=users["admin"],
              after={"seed": SEED, "weeks": weeks, "products": n_products, "customers": n_customers})
    db.session.commit()

    if csv_dir is not None:
        _write_csvs(csv_dir, products, customers, store_ids, csv_inv, csv_sales, csv_promos)

    summary = {
        "org_id": str(org_id), "days": D, "series": len(series), "sales_daily_rows": len(daily),
        "transactions": len(sales_rows), "sale_items": len(item_rows), "customers": n_customers,
        "products": n_products, "products_missing_cost": len(g["missing_cost"]), "inventory_rows": len(inv_rows),
        "inventory_stale": stale_rows, "slow_movers": [products[i]["sku"] for i in sorted(g["slow"])],
        "stockout_days": int(oos.sum()), "promotions": len(g["promos"]),
        "seconds": round(time.perf_counter() - t_start, 1),
        "timings": {k: round(v, 1) for k, v in timings.items()},
    }
    return summary


def _move(ids, org_id, store_id, product_id, delta, reason, after, at, note, actor, now):
    return {"id": ids(), "organization_id": org_id, "store_id": store_id, "product_id": product_id,
            "qty_delta": delta, "reason": reason, "ref_type": "seed", "ref_id": None, "note": note,
            "on_hand_after": after, "occurred_at": at, "actor_user_id": actor, "created_at": now, "updated_at": now}


def _seed_other_org(ids, now, password):
    """Tiny second tenant for isolation demos (same store codes / SKUs on purpose)."""
    from app.inventory.models import Inventory
    from app.organizations.models import Organization, Region, Store
    from app.products.models import Category, Product
    from app.extensions import db

    org_id = ids()
    db.session.execute(Organization.__table__.insert(), [
        {"id": org_id, "name": "Other Retail", "slug": OTHER_SLUG, "is_active": True, "created_at": now,
         "updated_at": now}])
    region = ids()
    _bulk(Region.__table__, [{"id": region, "organization_id": org_id, "code": "NORTH", "name": "North",
                              "created_at": now, "updated_at": now}])
    stores = [ids(), ids()]
    _bulk(Store.__table__, [{"id": stores[i], "organization_id": org_id, "region_id": region, "code": code,
                             "name": f"Other {code}", "lat": None, "lng": None, "timezone": TZ, "is_active": True,
                             "created_at": now, "updated_at": now} for i, code in enumerate(["DEL-01", "JAI-01"])])
    _users(org_id, ["admin", "store"], "other-retail.example", password, ids, [stores[0]], now)
    cat = ids()
    _bulk(Category.__table__, [{"id": cat, "organization_id": org_id, "parent_id": None, "code": "BEV",
                                "name": "Beverages", "created_at": now, "updated_at": now}])
    prods = [ids() for _ in range(10)]
    _bulk(Product.__table__, [{"id": prods[i], "organization_id": org_id, "sku": f"BEV-{i + 1:03d}",
                               "name": f"Other Cola {i + 1}", "category_id": cat, "cost_price": dec(20),
                               "selling_price": dec(30), "status": "active", "created_at": now, "updated_at": now}
                              for i in range(10)])
    _bulk(Inventory.__table__, [{"id": ids(), "organization_id": org_id, "store_id": s, "product_id": p,
                                 "on_hand": 50, "reserved": 0, "reorder_level": 10, "created_at": now,
                                 "updated_at": now} for s in stores for p in prods])


def _write_csvs(out: Path, products, customers, store_ids, csv_inv, csv_sales, csv_promos):
    out.mkdir(parents=True, exist_ok=True)

    def write(name, header, rows):
        with open(out / name, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(rows)

    sid_code = {sid: STORES[i][0] for i, sid in enumerate(store_ids)}
    write("regions.csv", ["code", "name"], REGIONS)
    write("stores.csv", ["code", "name", "region_code", "lat", "lng", "timezone"],
          [[s[0], s[1], s[2], s[3], s[4], TZ] for s in STORES])
    write("categories.csv", ["code", "name"], [[c[0], c[1]] for c in CATEGORIES])
    write("products.csv", ["sku", "name", "category_code", "cost_price", "selling_price", "status"],
          [[p["sku"], p["name"], CATEGORIES[p["cat"]][0], "" if p["cost"] is None else f"{p['cost']:.2f}",
            f"{p['price']:.2f}", "active"] for p in products])
    write("inventory.csv", ["store_code", "sku", "on_hand", "reorder_level"], csv_inv)
    write("customers.csv", ["external_ref", "marketing_consent", "home_store_code", "attr_age_band",
                            "attr_loyalty_tier", "attr_preferred_channel"],
          [[c["external_ref"], str(c["marketing_consent"]).lower(), sid_code[c["home_store_id"]],
            c["attributes"]["age_band"], c["attributes"]["loyalty_tier"], c["attributes"]["preferred_channel"]]
           for c in customers])
    write("sales.csv", ["external_txn_id", "store_code", "sold_at", "sku", "quantity", "unit_price",
                        "discount_amount", "customer_ref", "is_synthetic"], csv_sales)
    write("promotions_ground_truth.csv", ["name", "category_code", "start_date", "end_date", "discount_pct",
                                          "products", "stores", "true_elasticity", "true_lift", "observed_lift",
                                          "promo_units"], csv_promos)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--reset", action="store_true", help="delete existing demo orgs first")
    ap.add_argument("--end-date", type=date.fromisoformat, help="last sales day (default: yesterday, IST)")
    ap.add_argument("--weeks", type=int, default=104)
    ap.add_argument("--products", type=int, default=300)
    ap.add_argument("--customers", type=int, default=5000)
    ap.add_argument("--no-csv", action="store_true")
    args = ap.parse_args(argv)
    password = os.getenv("DEMO_PASSWORD") or "demo123"  # demo-only default; set DEMO_PASSWORD for anything shared

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from app import create_app

    app = create_app()
    with app.app_context():
        summary = seed(password, args.end_date, args.weeks, args.products, args.customers,
                       None if args.no_csv else CSV_DIR, args.reset)
    for k, v in summary.items():
        print(f"{k:>22}: {v}")
    print(f"{'users':>22}: {', '.join(f'{r}@demo-retail.example' for r in ROLES)} (+ admin@other-retail.example)")


if __name__ == "__main__":
    main()
