from datetime import timedelta

import sqlalchemy as sa

from app.common.models import ImportJob, ImportRejectedRow
from app.common.tenant import current_org_id
from app.common.types import utcnow
from app.extensions import db
from app.inventory.models import Inventory
from app.organizations.models import Store
from app.products.models import Product
from app.sales.models import Sale, SalesDaily

STALE_DAYS = 7
SAMPLE = 20


def _share(model, org) -> dict:
    total, synthetic = db.session.execute(
        sa.select(sa.func.count(), sa.func.count().filter(
            model.is_synthetic.is_(True) if model is Sale else model.value_kind == "synthetic"))
        .where(model.organization_id == org)).one()
    return {"rows": total, "synthetic_rows": synthetic, "share": round(synthetic / total, 4) if total else 0.0}


def data_quality() -> dict:
    org = current_org_id()
    missing = (Product.cost_price.is_(None) | Product.selling_price.is_(None)
               | (Product.cost_price == 0) | (Product.selling_price == 0))
    p_stmt = sa.select(Product.sku).where(Product.organization_id == org, missing)
    p_count = db.session.scalar(sa.select(sa.func.count()).select_from(p_stmt.subquery()))

    cutoff = utcnow() - timedelta(days=STALE_DAYS)
    s_stmt = (sa.select(Store.code, Product.sku, Inventory.updated_at)
              .join(Store, Store.id == Inventory.store_id).join(Product, Product.id == Inventory.product_id)
              .where(Inventory.organization_id == org, Inventory.updated_at < cutoff))
    s_count = db.session.scalar(sa.select(sa.func.count()).select_from(s_stmt.subquery()))

    by_kind = dict(db.session.execute(
        sa.select(ImportJob.kind, sa.func.count(ImportRejectedRow.id))
        .join(ImportJob, ImportJob.id == ImportRejectedRow.import_job_id)
        .where(ImportRejectedRow.organization_id == org).group_by(ImportJob.kind)).all())

    return {
        "products_missing_cost_or_price": {
            "count": p_count,
            "sample_skus": list(db.session.scalars(p_stmt.order_by(Product.sku).limit(SAMPLE))),
        },
        "inventory_stale": {
            "days": STALE_DAYS, "count": s_count,
            "sample": [{"store_code": c, "sku": s, "updated_at": u.isoformat()}
                       for c, s, u in db.session.execute(s_stmt.order_by(Inventory.updated_at).limit(SAMPLE))],
        },
        "rejected_rows": {"total": sum(by_kind.values()), "by_kind": by_kind},
        "synthetic_share": {"sales": _share(Sale, org), "sales_daily": _share(SalesDaily, org)},
    }
