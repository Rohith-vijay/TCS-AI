"""CSV import engine: validate in 5,000-row chunks with pandas, upsert valid rows, keep rejects.

Idempotent by design: products / inventory / customers are upserts that skip unchanged rows;
sales skip transactions already stored for (org, store, external_txn_id). Re-importing a file adds nothing.
"""
import io
import logging
import uuid
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

import pandas as pd
import sqlalchemy as sa

from app.common import audit, jobs
from app.common.models import ImportJob, ImportRejectedRow
from app.common.types import utcnow
from app.customers.models import Customer
from app.customers.schemas import PII_KEY
from app.extensions import db
from app.inventory.models import Inventory, StockMovement
from app.organizations.models import Store
from app.products.models import Category, Product
from app.sales.models import Sale, SaleItem
from app.sales.services import local_day, refresh_sales_daily, store_timezones, today_local

log = logging.getLogger(__name__)
CHUNK_ROWS = 5000
MAX_MONEY = Decimal("9999999999.99")
CENT = Decimal("0.01")
TRUE = {"true", "1", "yes", "y", "t"}
FALSE = {"false", "0", "no", "n", "f"}
PRODUCT_STATUSES = {"active", "inactive", "discontinued"}

# kind -> (columns in template order, required columns, example row)
SPECS = {
    "products": (["sku", "name", "category_code", "cost_price", "selling_price", "status"],
                 ["sku", "name"],
                 ["COLA-330", "Cola 330ml can", "BEV", "18.50", "30.00", "active"]),
    "inventory": (["store_code", "sku", "on_hand", "reorder_level"],
                  ["store_code", "sku", "on_hand"],
                  ["BLR-01", "COLA-330", "120", "30"]),
    "customers": (["external_ref", "marketing_consent", "home_store_code", "attr_age_band", "attr_loyalty_tier"],
                  ["external_ref"],
                  ["LOY-000123", "true", "BLR-01", "25-34", "gold"]),
    "sales": (["external_txn_id", "store_code", "sold_at", "sku", "quantity", "unit_price", "discount_amount",
               "customer_ref", "is_synthetic"],
              ["external_txn_id", "store_code", "sold_at", "sku", "quantity", "unit_price"],
              ["TXN-0001", "BLR-01", "2026-03-01T10:15:00Z", "COLA-330", "2", "30.00", "6.00", "LOY-000123",
               "false"]),
}
KINDS = tuple(SPECS)


def _pairs(stmt) -> list:
    return db.session.execute(stmt).all()  # Result has .keys(), so dict(Result) would misbehave


class ImportFatal(Exception):
    """Whole-file problem (bad header, unreadable CSV): the job fails, nothing is imported."""


# ---------- per-row validation helpers ----------

class Reasons:
    def __init__(self, df: pd.DataFrame):
        self.s = pd.Series("", index=df.index, dtype=object)

    def add(self, mask, msg: str) -> None:
        mask = pd.Series(mask, index=self.s.index).fillna(False).astype(bool)
        if mask.any():
            cur = self.s[mask]
            self.s[mask] = cur.where(cur == "", cur + "; ") + msg

    @property
    def ok(self) -> pd.Series:
        return self.s == ""


def _col(df, name) -> pd.Series:
    return df[name] if name in df else pd.Series("", index=df.index, dtype=object)


def _required(df, r, cols):
    for c in cols:
        r.add(_col(df, c) == "", f"{c} is required")


def _maxlen(df, r, col, n):
    r.add(_col(df, col).str.len() > n, f"{col} longer than {n} characters")


def _number(df, r, col, *, integer=False, min_value=None, gt=None) -> pd.Series:
    s = _col(df, col)
    blank = s == ""
    v = pd.to_numeric(s.where(~blank), errors="coerce")
    r.add(~blank & v.isna(), f"{col} is not a number")
    if integer:
        r.add(v.notna() & (v % 1 != 0), f"{col} must be a whole number")
    if min_value is not None:
        r.add(v.notna() & (v < min_value), f"{col} must be >= {min_value}")
    if gt is not None:
        r.add(v.notna() & (v <= gt), f"{col} must be > {gt}")
    r.add(v.notna() & (v.abs() > float(MAX_MONEY)), f"{col} is too large")
    return v


def _bool(df, r, col) -> pd.Series:
    s = _col(df, col).str.lower()
    r.add((s != "") & ~s.isin(TRUE | FALSE), f"{col} must be true/false")
    return s.map(lambda x: True if x in TRUE else (False if x in FALSE else None))


def _money(text: str) -> Decimal | None:
    if text == "":
        return None
    try:
        return Decimal(text).quantize(CENT, rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return None


def _lookup(df, r, col, mapping: dict, label: str) -> pd.Series:
    s = _col(df, col)
    ids = s.map(mapping)
    r.add((s != "") & ids.isna(), f"unknown {label}")
    return ids


def _dedupe(ctx, df, r, key: pd.Series, label: str) -> None:
    """Reject later rows whose key already appeared (valid) earlier in the file; first one wins."""
    dup = pd.Series(False, index=df.index)
    msgs = {}
    for idx in df.index[r.ok]:
        k = key[idx]
        if k in ctx.seen:
            dup[idx] = True
            msgs[idx] = f"duplicate {label} (first seen at row {ctx.seen[k]})"
        else:
            ctx.seen[k] = int(idx) + 2
    for idx, m in msgs.items():
        r.add(pd.Series(df.index == idx, index=df.index), m)


# ---------- job context ----------

@dataclass
class Ctx:
    job_id: uuid.UUID
    org_id: uuid.UUID
    actor_id: uuid.UUID | None
    kind: str
    stores: dict = field(default_factory=dict)       # code -> id
    store_tz: dict = field(default_factory=dict)     # id -> tz
    products: dict = field(default_factory=dict)     # sku -> id
    categories: dict = field(default_factory=dict)   # code -> id
    seen: dict = field(default_factory=dict)
    job_sales: dict = field(default_factory=dict)    # (store_id, txn) -> sale_id created by this job
    daily_keys: list = field(default_factory=list)
    counts: dict = field(default_factory=lambda: dict(total=0, inserted=0, updated=0, skipped=0, rejected=0))

    def load_refs(self):
        org = self.org_id
        self.stores = dict(_pairs(sa.select(Store.code, Store.id).where(Store.organization_id == org)))
        self.store_tz = store_timezones(org, self.stores.values())
        if self.kind in ("inventory", "sales"):
            self.products = dict(_pairs(
                sa.select(Product.sku, Product.id).where(Product.organization_id == org)))
        if self.kind == "products":
            self.categories = dict(_pairs(
                sa.select(Category.code, Category.id).where(Category.organization_id == org)))


def _reject(ctx, df, r) -> None:
    bad = df[~r.ok]
    if bad.empty:
        return
    now = utcnow()
    db.session.execute(sa.insert(ImportRejectedRow), [
        {"id": uuid.uuid4(), "organization_id": ctx.org_id, "import_job_id": ctx.job_id,
         "row_number": int(idx) + 2, "reason": r.s[idx], "data": row, "created_at": now, "updated_at": now}
        for idx, row in zip(bad.index, bad.to_dict("records"))])
    ctx.counts["rejected"] += len(bad)


def _late_reject(ctx, df, r, idx, msg):
    r.add(pd.Series(df.index == idx, index=df.index), msg)


# ---------- kinds ----------

def _products(ctx: Ctx, df: pd.DataFrame) -> None:
    r = Reasons(df)
    _required(df, r, ["sku", "name"])
    _maxlen(df, r, "sku", 64)
    _maxlen(df, r, "name", 255)
    for c in ("cost_price", "selling_price"):
        _number(df, r, c, min_value=0)
    status = _col(df, "status").str.lower().replace("", "active")
    r.add(~status.isin(PRODUCT_STATUSES), "status must be active, inactive or discontinued")
    cat_ids = _lookup(df, r, "category_code", ctx.categories, "category_code")
    _dedupe(ctx, df, r, df["sku"], "sku")

    ok = df[r.ok]
    existing = {p.sku: p for p in db.session.execute(
        sa.select(Product.id, Product.sku, Product.name, Product.category_id, Product.cost_price,
                  Product.selling_price, Product.status)
        .where(Product.organization_id == ctx.org_id, Product.sku.in_(ok["sku"].tolist())))}
    now, ins, upd = utcnow(), [], []
    for idx, row in ok.iterrows():
        vals = {"name": row["name"], "category_id": None if pd.isna(cat_ids[idx]) else cat_ids[idx],
                "cost_price": _money(row.get("cost_price", "")), "selling_price": _money(row.get("selling_price", "")),
                "status": status[idx]}
        cur = existing.get(row["sku"])
        if cur is None:
            ins.append({"id": uuid.uuid4(), "organization_id": ctx.org_id, "sku": row["sku"], **vals,
                        "created_at": now, "updated_at": now})
        elif any(getattr(cur, k) != v for k, v in vals.items()):
            upd.append({"id": cur.id, **vals, "updated_at": now})
        else:
            ctx.counts["skipped"] += 1
    if ins:
        db.session.execute(sa.insert(Product), ins)
    if upd:
        db.session.execute(sa.update(Product), upd)
    ctx.counts["inserted"] += len(ins)
    ctx.counts["updated"] += len(upd)
    _reject(ctx, df, r)


def _inventory(ctx: Ctx, df: pd.DataFrame) -> None:
    r = Reasons(df)
    _required(df, r, ["store_code", "sku", "on_hand"])
    store_ids = _lookup(df, r, "store_code", ctx.stores, "store_code")
    product_ids = _lookup(df, r, "sku", ctx.products, "sku")
    on_hand = _number(df, r, "on_hand", integer=True, min_value=0)
    reorder = _number(df, r, "reorder_level", integer=True, min_value=0)
    _dedupe(ctx, df, r, store_ids.astype(str) + "|" + product_ids.astype(str), "store_code + sku")

    ok_idx = df.index[r.ok]
    existing = {(i.store_id, i.product_id): i for i in db.session.execute(
        sa.select(Inventory.id, Inventory.store_id, Inventory.product_id, Inventory.on_hand, Inventory.reserved,
                  Inventory.reorder_level)
        .where(Inventory.organization_id == ctx.org_id,
               Inventory.store_id.in_(set(store_ids[ok_idx])), Inventory.product_id.in_(set(product_ids[ok_idx]))))}
    now, ins, upd, moves, keys = utcnow(), [], [], [], []
    for idx in ok_idx:
        sid, pid, qty = store_ids[idx], product_ids[idx], int(on_hand[idx])
        rl = None if pd.isna(reorder[idx]) else int(reorder[idx])
        cur = existing.get((sid, pid))
        if cur is None:
            ins.append({"id": uuid.uuid4(), "organization_id": ctx.org_id, "store_id": sid, "product_id": pid,
                        "on_hand": qty, "reserved": 0, "reorder_level": rl or 0, "created_at": now, "updated_at": now})
            delta = qty
        else:
            if qty < cur.reserved:
                _late_reject(ctx, df, r, idx, f"on_hand {qty} is below reserved quantity {cur.reserved}")
                continue
            new_rl = cur.reorder_level if rl is None else rl
            if qty == cur.on_hand and new_rl == cur.reorder_level:
                ctx.counts["skipped"] += 1
                continue
            upd.append({"id": cur.id, "on_hand": qty, "reorder_level": new_rl, "updated_at": now})
            delta = qty - cur.on_hand
        if delta:
            moves.append({"id": uuid.uuid4(), "organization_id": ctx.org_id, "store_id": sid, "product_id": pid,
                          "qty_delta": delta, "reason": "adjustment", "ref_type": "import",
                          "ref_id": str(ctx.job_id), "note": "stock count import", "on_hand_after": qty,
                          "occurred_at": now, "actor_user_id": ctx.actor_id, "created_at": now, "updated_at": now})
            keys.append((sid, pid, today_local(ctx.store_tz.get(sid, "UTC"))))
    if ins:
        db.session.execute(sa.insert(Inventory), ins)
    if upd:
        db.session.execute(sa.update(Inventory), upd)
    if moves:
        db.session.execute(sa.insert(StockMovement), moves)
    ctx.counts["inserted"] += len(ins)
    ctx.counts["updated"] += len(upd)
    if keys:
        ctx.daily_keys.append(pd.DataFrame(keys, columns=["store_id", "product_id", "day"]))
    _reject(ctx, df, r)


def _customers(ctx: Ctx, df: pd.DataFrame) -> None:
    r = Reasons(df)
    _required(df, r, ["external_ref"])
    _maxlen(df, r, "external_ref", 128)
    consent = _bool(df, r, "marketing_consent")
    home = _lookup(df, r, "home_store_code", ctx.stores, "home_store_code")
    attr_cols = [c for c in df.columns if c.startswith("attr_")]
    for c in attr_cols:
        _maxlen(df, r, c, 500)
    _dedupe(ctx, df, r, df["external_ref"], "external_ref")

    ok = df[r.ok]
    existing = {c.external_ref: c for c in db.session.execute(
        sa.select(Customer.id, Customer.external_ref, Customer.marketing_consent, Customer.home_store_id,
                  Customer.attributes)
        .where(Customer.organization_id == ctx.org_id, Customer.external_ref.in_(ok["external_ref"].tolist())))}
    now, ins, upd = utcnow(), [], []
    for idx, row in ok.iterrows():
        attrs = {c[5:]: row[c] for c in attr_cols if row[c] != ""}
        home_id = None if pd.isna(home[idx]) else home[idx]
        cur = existing.get(row["external_ref"])
        if cur is None:
            ins.append({"id": uuid.uuid4(), "organization_id": ctx.org_id, "external_ref": row["external_ref"],
                        "marketing_consent": bool(consent[idx]), "consent_updated_at": now,
                        "home_store_id": home_id, "attributes": attrs, "created_at": now, "updated_at": now})
            continue
        vals = {"marketing_consent": cur.marketing_consent if consent[idx] is None else bool(consent[idx]),
                "home_store_id": home_id if row.get("home_store_code", "") != "" else cur.home_store_id,
                "attributes": {**(cur.attributes or {}), **attrs}}
        if all(getattr(cur, k) == v for k, v in vals.items()):
            ctx.counts["skipped"] += 1
            continue
        if vals["marketing_consent"] != cur.marketing_consent:
            vals["consent_updated_at"] = now
        upd.append({"id": cur.id, **vals, "updated_at": now})
    if ins:
        db.session.execute(sa.insert(Customer), ins)
    for u in upd:  # rows differ in keys (consent_updated_at), so not one executemany
        db.session.execute(sa.update(Customer).where(Customer.id == u["id"]).values(
            **{k: v for k, v in u.items() if k != "id"}))
    ctx.counts["inserted"] += len(ins)
    ctx.counts["updated"] += len(upd)
    _reject(ctx, df, r)


def _sales(ctx: Ctx, df: pd.DataFrame) -> None:
    r = Reasons(df)
    _required(df, r, SPECS["sales"][1])
    _maxlen(df, r, "external_txn_id", 128)
    store_ids = _lookup(df, r, "store_code", ctx.stores, "store_code")
    product_ids = _lookup(df, r, "sku", ctx.products, "sku")
    sold_at = pd.to_datetime(_col(df, "sold_at"), utc=True, errors="coerce", format="ISO8601")
    r.add((_col(df, "sold_at") != "") & sold_at.isna(), "sold_at is not an ISO-8601 datetime")
    qty = _number(df, r, "quantity", integer=True, gt=0)
    price = _number(df, r, "unit_price", min_value=0)
    disc = _number(df, r, "discount_amount", min_value=0).fillna(0)
    r.add(qty.notna() & price.notna() & (disc > qty * price), "discount_amount exceeds quantity x unit_price")
    synthetic = _bool(df, r, "is_synthetic")

    refs = _col(df, "customer_ref")
    wanted = set(refs[(refs != "") & r.ok])
    cust = dict(_pairs(sa.select(Customer.external_ref, Customer.id).where(
        Customer.organization_id == ctx.org_id, Customer.external_ref.in_(wanted)))) if wanted else {}
    cust_ids = refs.map(cust)
    r.add((refs != "") & cust_ids.isna(), "unknown customer_ref")

    ok_idx = df.index[r.ok]
    txns = set(df.loc[ok_idx, "external_txn_id"])
    in_db = {(s, t) for s, t in db.session.execute(
        sa.select(Sale.store_id, Sale.external_txn_id).where(
            Sale.organization_id == ctx.org_id, Sale.external_txn_id.in_(txns)))} if txns else set()

    disc_txt = _col(df, "discount_amount")  # optional column
    now, sales, items, key_rows = utcnow(), [], [], []
    for idx in ok_idx:
        key = (store_ids[idx], df.at[idx, "external_txn_id"])
        sale_id = ctx.job_sales.get(key)
        if sale_id is None:
            if key in in_db:  # already imported (this or an earlier file): skip, never duplicate
                ctx.counts["skipped"] += 1
                continue
            sale_id = ctx.job_sales[key] = uuid.uuid4()
            sales.append({"id": sale_id, "organization_id": ctx.org_id, "store_id": key[0],
                          "customer_id": None if pd.isna(cust_ids[idx]) else cust_ids[idx],
                          "external_txn_id": key[1], "sold_at": sold_at[idx].to_pydatetime(),
                          "total_amount": Decimal("0.00"), "discount_amount": Decimal("0.00"),
                          "is_synthetic": bool(synthetic[idx]), "import_job_id": ctx.job_id,
                          "created_at": now, "updated_at": now})
        unit = _money(df.at[idx, "unit_price"])
        d = _money(disc_txt[idx]) if disc_txt[idx] != "" else Decimal("0.00")
        items.append({"id": uuid.uuid4(), "organization_id": ctx.org_id, "sale_id": sale_id,
                      "product_id": product_ids[idx], "quantity": int(qty[idx]), "unit_price": unit,
                      "discount_amount": d, "line_total": unit * int(qty[idx]) - d,
                      "created_at": now, "updated_at": now})
        key_rows.append(idx)
    if sales:
        db.session.execute(sa.insert(Sale), sales)
    if items:
        db.session.execute(sa.insert(SaleItem), items)
        ctx.counts["inserted"] += len(items)
        k = pd.DataFrame({"store_id": store_ids[key_rows].to_numpy(), "product_id": product_ids[key_rows].to_numpy(),
                          "ts": sold_at[key_rows].to_numpy()})
        k["ts"] = pd.to_datetime(k["ts"], utc=True)
        k["day"] = local_day(k["ts"], k["store_id"], ctx.store_tz)
        ctx.daily_keys.append(k[["store_id", "product_id", "day"]])
    _reject(ctx, df, r)


PROCESSORS = {"products": _products, "inventory": _inventory, "customers": _customers, "sales": _sales}


# ---------- driver ----------

def _normalise(df: pd.DataFrame) -> pd.DataFrame:
    df.columns = [str(c).strip().lower() for c in df.columns]
    for c in df.columns:
        df[c] = df[c].astype(str).str.strip()
    return df


def _check_header(kind: str, columns: list[str]) -> None:
    allowed, required, _ = SPECS[kind]
    missing = [c for c in required if c not in columns]
    if missing:
        raise ImportFatal(f"Missing required column(s): {', '.join(missing)}.")
    extra = [c for c in columns if c not in allowed and not (kind == "customers" and c.startswith("attr_"))]
    if extra:
        raise ImportFatal(f"Unexpected column(s): {', '.join(extra)}. Download the template for the expected header.")
    if kind == "customers":
        pii = [c for c in columns if c.startswith("attr_") and PII_KEY.search(c[5:])]
        if pii:
            raise ImportFatal(f"Personal data columns are not allowed: {', '.join(pii)}.")
    if len(set(columns)) != len(columns):
        raise ImportFatal("Duplicate column names in header.")


def _read(data: bytes, **kw):
    return pd.read_csv(io.BytesIO(data), dtype=str, keep_default_na=False, encoding="utf-8-sig", **kw)


def _finish_sales(ctx: Ctx) -> None:
    """Totals for sales created by this job, computed from their items."""
    items = SaleItem.__table__
    tot = sa.select(sa.func.coalesce(sa.func.sum(items.c.line_total), 0)).where(
        items.c.sale_id == Sale.__table__.c.id).scalar_subquery()
    dis = sa.select(sa.func.coalesce(sa.func.sum(items.c.discount_amount), 0)).where(
        items.c.sale_id == Sale.__table__.c.id).scalar_subquery()
    db.session.execute(sa.update(Sale.__table__).where(Sale.__table__.c.import_job_id == ctx.job_id)
                       .values(total_amount=tot, discount_amount=dis))


def run(job_id: uuid.UUID) -> None:
    job = db.session.get(ImportJob, job_id)
    if job is None or job.status != "queued":
        return  # unknown, or already processed (task redelivery)
    job.status, job.started_at = "running", utcnow()
    db.session.commit()
    ctx = Ctx(job_id=job.id, org_id=job.organization_id, actor_id=job.created_by, kind=job.kind)
    try:
        data = job.file_data or b""
        try:
            header = list(_normalise(_read(data, nrows=0)).columns)
        except (pd.errors.EmptyDataError, UnicodeDecodeError):
            raise ImportFatal("File is empty or not UTF-8 CSV.")
        _check_header(job.kind, header)
        ctx.load_refs()
        process = PROCESSORS[job.kind]
        estimate = max(data.count(b"\n") - 1, 1)  # rough row count for the progress bar
        jobs.report(job_id, 2, "Validating rows")
        try:
            for chunk in _read(data, chunksize=CHUNK_ROWS):
                chunk = _normalise(chunk)
                ctx.counts["total"] += len(chunk)
                process(ctx, chunk)
                _save_counts(job, ctx)
                db.session.commit()
                done = ctx.counts["total"]
                jobs.report(job_id, 2 + 88 * min(done / estimate, 1.0),
                            f"Processed {done:,} of ~{estimate:,} rows ({ctx.counts['rejected']:,} rejected)")
        except pd.errors.ParserError as e:
            raise ImportFatal(f"Malformed CSV: {e}")
        if job.kind == "sales":
            _finish_sales(ctx)
        if ctx.daily_keys:
            jobs.report(job_id, 92, "Refreshing daily sales")
            refresh_sales_daily(ctx.org_id, pd.concat(ctx.daily_keys, ignore_index=True))
        job.status, job.finished_at = "succeeded", utcnow()
        _save_counts(job, ctx)
        audit.log("import.complete", job, after={"kind": job.kind, **ctx.counts}, actor_id=ctx.actor_id)
        db.session.commit()
        c = ctx.counts
        jobs.finish(job_id, "succeeded", f"{c['inserted']:,} inserted, {c['updated']:,} updated, "
                                         f"{c['skipped']:,} unchanged, {c['rejected']:,} rejected", result=dict(c))
    except Exception as e:
        db.session.rollback()
        fatal = isinstance(e, ImportFatal)
        if not fatal:
            log.exception("import_failed", extra={"extra_fields": {"job_id": str(job_id)}})
        job = db.session.get(ImportJob, job_id)
        job.status, job.finished_at = "failed", utcnow()
        job.error_message = str(e) if fatal else "Internal error while importing; rows committed so far are kept."
        audit.log("import.failed", job, after={"kind": job.kind, "error": job.error_message}, actor_id=ctx.actor_id)
        db.session.commit()
        jobs.finish(job_id, "failed", job.error_message)


def _save_counts(job: ImportJob, ctx: Ctx) -> None:
    c = ctx.counts
    job.total_rows, job.inserted_rows, job.updated_rows = c["total"], c["inserted"], c["updated"]
    job.skipped_rows, job.rejected_rows = c["skipped"], c["rejected"]
