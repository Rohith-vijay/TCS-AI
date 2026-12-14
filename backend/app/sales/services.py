"""SalesDaily maintenance. A day is the STORE-LOCAL calendar day (Store.timezone)."""
import uuid
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

import pandas as pd
import sqlalchemy as sa

from app.common.types import utcnow
from app.extensions import db
from app.inventory.models import StockMovement
from app.organizations.models import Store
from app.sales.models import Sale, SaleItem, SalesDaily

UPSERT_BATCH = 1000


def store_timezones(org_id, store_ids) -> dict:
    rows = db.session.execute(sa.select(Store.id, Store.timezone).where(
        Store.organization_id == org_id, Store.id.in_(list(store_ids))))
    return {sid: (tz or "UTC") for sid, tz in rows}


def local_day(ts: pd.Series, store_ids: pd.Series, tzs: dict) -> pd.Series:
    """UTC timestamps -> store-local date (vectorised per timezone)."""
    out = pd.Series(pd.NaT, index=ts.index, dtype="object")
    tz_col = store_ids.map(tzs).fillna("UTC")
    for tz, idx in tz_col.groupby(tz_col).groups.items():
        out.loc[idx] = ts.loc[idx].dt.tz_convert(tz).dt.date
    return out


def today_local(tz: str) -> date:
    return pd.Timestamp.now(tz="UTC").tz_convert(tz).date()


def _day_start_utc(days: pd.Series, store_ids: pd.Series, tzs: dict) -> pd.Series:
    out = pd.Series(pd.NaT, index=days.index, dtype="datetime64[ns, UTC]")
    tz_col = store_ids.map(tzs).fillna("UTC")
    for tz, idx in tz_col.groupby(tz_col).groups.items():
        local = pd.to_datetime(days.loc[idx].astype(str)).dt.tz_localize(tz)
        out.loc[idx] = local.dt.tz_convert("UTC")
    return out


def _sales_agg(org_id, keys: pd.DataFrame, tzs: dict, lo: datetime, hi: datetime) -> pd.DataFrame:
    stmt = (sa.select(Sale.store_id, Sale.sold_at, Sale.is_synthetic, SaleItem.product_id, SaleItem.quantity,
                      SaleItem.unit_price, SaleItem.discount_amount, SaleItem.line_total)
            .join(Sale, Sale.id == SaleItem.sale_id)
            .where(Sale.organization_id == org_id, Sale.store_id.in_(keys.store_id.unique().tolist()),
                   SaleItem.product_id.in_(keys.product_id.unique().tolist()),
                   Sale.sold_at >= lo, Sale.sold_at < hi))
    df = pd.DataFrame(db.session.execute(stmt).all(),
                      columns=["store_id", "sold_at", "is_synthetic", "product_id", "quantity", "unit_price",
                               "discount_amount", "line_total"])
    cols = ["store_id", "product_id", "day", "units", "revenue", "gross", "discount", "all_synthetic"]
    if df.empty:
        return pd.DataFrame(columns=cols)
    df["sold_at"] = pd.to_datetime(df["sold_at"], utc=True)
    df["day"] = local_day(df["sold_at"], df["store_id"], tzs)
    for c in ("unit_price", "discount_amount", "line_total"):
        df[c] = df[c].astype(float)
    df["gross"] = df["quantity"] * df["unit_price"]
    return (df.groupby(["store_id", "product_id", "day"], as_index=False)
              .agg(units=("quantity", "sum"), revenue=("line_total", "sum"), gross=("gross", "sum"),
                   discount=("discount_amount", "sum"), all_synthetic=("is_synthetic", "all")))[cols]


def _out_of_stock(org_id, keys: pd.DataFrame, tzs: dict, hi: datetime) -> pd.Series:
    """True when stock hit 0 that day: opening balance <= 0, or any movement that day left on_hand <= 0."""
    stmt = (sa.select(StockMovement.store_id, StockMovement.product_id, StockMovement.occurred_at,
                      StockMovement.on_hand_after)
            .where(StockMovement.organization_id == org_id,
                   StockMovement.store_id.in_(keys.store_id.unique().tolist()),
                   StockMovement.product_id.in_(keys.product_id.unique().tolist()),
                   StockMovement.occurred_at < hi, StockMovement.on_hand_after.is_not(None)))
    mv = pd.DataFrame(db.session.execute(stmt).all(),
                      columns=["store_id", "product_id", "occurred_at", "on_hand_after"])
    if mv.empty:
        return pd.Series(False, index=keys.index)
    mv["occurred_at"] = pd.to_datetime(mv["occurred_at"], utc=True).astype("datetime64[ns, UTC]")
    mv["day"] = local_day(mv["occurred_at"], mv["store_id"], tzs)
    in_day = mv.groupby(["store_id", "product_id", "day"])["on_hand_after"].min().rename("in_day_min")

    k = keys.reset_index().copy()
    k["day_start"] = _day_start_utc(k["day"], k["store_id"], tzs).astype("datetime64[ns, UTC]")
    k["pair"] = k["store_id"].astype(str) + "|" + k["product_id"].astype(str)
    mv["pair"] = mv["store_id"].astype(str) + "|" + mv["product_id"].astype(str)
    opening = pd.merge_asof(
        k.sort_values("day_start"), mv.sort_values("occurred_at")[["pair", "occurred_at", "on_hand_after"]],
        left_on="day_start", right_on="occurred_at", by="pair", direction="backward", allow_exact_matches=False,
    ).set_index("index")["on_hand_after"].reindex(k["index"])
    k = k.join(in_day, on=["store_id", "product_id", "day"])
    oos = (opening.to_numpy() <= 0) & pd.notna(opening.to_numpy())
    oos |= (k["in_day_min"] <= 0).to_numpy()
    return pd.Series(oos, index=keys.index)


def refresh_sales_daily(org_id: uuid.UUID, keys: pd.DataFrame) -> int:
    """Recompute SalesDaily for (store_id, product_id, day) keys from sales + stock movements. Upsert."""
    keys = keys[["store_id", "product_id", "day"]].drop_duplicates().reset_index(drop=True)
    if keys.empty:
        return 0
    tzs = store_timezones(org_id, keys["store_id"].unique())
    lo = datetime.combine(min(keys["day"]), time.min, tzinfo=timezone.utc) - timedelta(days=1)
    hi = datetime.combine(max(keys["day"]), time.min, tzinfo=timezone.utc) + timedelta(days=2)

    agg = _sales_agg(org_id, keys, tzs, lo, hi)
    df = keys.merge(agg, on=["store_id", "product_id", "day"], how="left")
    df["units"] = df["units"].fillna(0).astype(int)
    for c in ("revenue", "gross", "discount"):
        df[c] = df[c].fillna(0.0).astype(float)
    df["all_synthetic"] = df["all_synthetic"].astype("boolean").fillna(False).astype(bool)
    df["was_out_of_stock"] = _out_of_stock(org_id, keys, tzs, hi).to_numpy()

    now = utcnow()
    rows = [{
        "id": uuid.uuid4(), "organization_id": org_id, "store_id": r.store_id, "product_id": r.product_id,
        "day": r.day, "units": int(r.units), "revenue": Decimal(f"{r.revenue:.2f}"),
        "is_promo": bool(r.discount > 0),
        "discount_pct": Decimal(f"{(r.discount / r.gross * 100) if r.gross else 0:.2f}"),
        "was_out_of_stock": bool(r.was_out_of_stock),
        "value_kind": "synthetic" if (r.units and r.all_synthetic) else "actual",
        "created_at": now, "updated_at": now,
    } for r in df.itertuples(index=False)]
    _upsert(rows)
    return len(rows)


def _upsert(rows: list[dict]) -> None:
    dialect = db.session.get_bind().dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    table = SalesDaily.__table__
    for i in range(0, len(rows), UPSERT_BATCH):
        stmt = insert(table).values(rows[i:i + UPSERT_BATCH])
        stmt = stmt.on_conflict_do_update(
            index_elements=["organization_id", "store_id", "product_id", "day"],
            set_={c: stmt.excluded[c] for c in ("units", "revenue", "is_promo", "discount_pct",
                                                 "was_out_of_stock", "value_kind", "updated_at")})
        db.session.execute(stmt)
