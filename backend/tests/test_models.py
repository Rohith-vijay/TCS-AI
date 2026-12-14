from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from app.models import (ALL_MODELS, AuditLog, ImportRejectedRow, Job, Campaign, CampaignApproval, CampaignItem, Category,
                        Customer, Forecast, ImportJob, Inventory, ModelRun, Notification, Organization,
                        PolicyConfig, Product, Recommendation, Region, Sale, SaleItem, SalesDaily,
                        Segment, SegmentMembership, SegmentStorePresence, StockMovement, Store, User,
                        UserStore)

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _seed(db):
    s = db.session
    org = Organization(name="Acme", slug="acme")
    s.add(org)
    s.flush()
    o = {"organization_id": org.id}
    user = User(**o, email="a@acme.test", password_hash="x", role="admin")
    region = Region(**o, code="N", name="North")
    s.add_all([user, region])
    s.flush()
    store = Store(**o, region_id=region.id, code="S1", name="Store 1", lat=Decimal("12.9716"),
                  lng=Decimal("77.5946"), timezone="Asia/Kolkata")
    cat = Category(**o, code="BEV", name="Beverages")
    run = ModelRun(**o, kind="forecast", status="succeeded")
    job = ImportJob(**o, kind="sales")
    s.add_all([store, cat, run, job])
    s.flush()
    product = Product(**o, sku="SKU1", name="Cola", category_id=cat.id, cost_price=Decimal("10.00"),
                      selling_price=Decimal("15.00"))
    customer = Customer(**o, external_ref="C1", marketing_consent=True, attributes={"age_band": "25-34"})
    segment = Segment(**o, name="Young", method="rule", model_run_id=run.id)
    campaign = Campaign(**o, name="Summer", start_date=date(2026, 6, 1), end_date=date(2026, 6, 7),
                        budget=Decimal("1000.00"), control_group={"pct": 10}, created_by=user.id)
    s.add_all([product, customer, segment, campaign, UserStore(**o, user_id=user.id, store_id=store.id)])
    s.flush()
    sale = Sale(**o, store_id=store.id, customer_id=customer.id, external_txn_id="T1", sold_at=NOW,
                total_amount=Decimal("15.00"), import_job_id=job.id)
    rec = Recommendation(**o, product_id=product.id, store_id=store.id, segment_id=segment.id,
                         discount_pct=Decimal("10.00"), start_date=date(2026, 6, 1), end_date=date(2026, 6, 7),
                         input_snapshot={"on_hand": 100}, policy_version=1, model_run_id=run.id)
    s.add_all([sale, rec])
    s.flush()
    s.add_all([
        Inventory(**o, store_id=store.id, product_id=product.id, on_hand=100, reserved=5, reorder_level=20),
        StockMovement(**o, store_id=store.id, product_id=product.id, qty_delta=-1, reason="sale",
                      actor_user_id=user.id),
        SaleItem(**o, sale_id=sale.id, product_id=product.id, quantity=1, unit_price=Decimal("15.00"),
                 line_total=Decimal("15.00")),
        SegmentMembership(**o, segment_id=segment.id, customer_id=customer.id, score=0.9),
        SegmentStorePresence(**o, segment_id=segment.id, store_id=store.id, customers=1,
                             sales_share=Decimal("0.2500")),
        Forecast(**o, model_run_id=run.id, store_id=store.id, product_id=product.id, day=date(2026, 6, 1),
                 units_pred=Decimal("12.500")),
        CampaignItem(**o, campaign_id=campaign.id, recommendation_id=rec.id, product_id=product.id,
                     store_id=store.id, segment_id=segment.id, discount_pct=Decimal("10.00"), reserved_qty=10),
        CampaignApproval(**o, campaign_id=campaign.id, approver_user_id=user.id, stage="marketing",
                         decision="approved"),
        PolicyConfig(**o, scope="org", scope_key="org", min_margin_pct=Decimal("15.00"),
                     max_discount_pct=Decimal("40.00"), safety_buffer_pct=Decimal("10.00"),
                     finance_review_discount_pct=Decimal("30.00"), finance_review_budget=Decimal("50000.00")),
        AuditLog(**o, actor_user_id=user.id, action="create", entity_type="products",
                 entity_id=str(product.id), after={"sku": "SKU1"}),
        Notification(**o, user_id=user.id, kind="campaign", title="Approved"),
        ImportRejectedRow(**o, import_job_id=job.id, row_number=2, reason="bad", data={"sku": ""}),
        Job(**o, type="import", status="running", progress=40, message="chunk 2 of 5"),
        SalesDaily(**o, store_id=store.id, product_id=product.id, day=date(2026, 5, 1), units=3,
                   revenue=Decimal("45.00")),
    ])
    s.commit()
    return org, store, product


def test_one_row_per_model(db):
    _seed(db)
    for model in ALL_MODELS:
        assert db.session.scalar(sa.select(sa.func.count()).select_from(model)) == 1, model.__name__


def test_value_kind_defaults_and_utc(db):
    _seed(db)
    assert db.session.scalars(sa.select(Forecast)).one().value_kind == "forecast"
    assert db.session.scalars(sa.select(SalesDaily)).one().value_kind == "actual"
    db.session.expire_all()
    assert db.session.scalars(sa.select(Sale)).one().sold_at.tzinfo is not None


def test_unique_sku_per_org(db):
    org, _, _ = _seed(db)
    db.session.add(Product(organization_id=org.id, sku="SKU1", name="Dup", cost_price=1, selling_price=2))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_enum_check_rejects_bad_value(db):
    org, _, _ = _seed(db)
    with pytest.raises(Exception):
        db.session.add(User(organization_id=org.id, email="b@acme.test", password_hash="x", role="root"))
        db.session.commit()
    db.session.rollback()


def test_policy_scope_target_check(db):
    org, _, product = _seed(db)
    db.session.add(PolicyConfig(organization_id=org.id, scope="org", scope_key="x", product_id=product.id,
                                min_margin_pct=1, max_discount_pct=1, safety_buffer_pct=1,
                                finance_review_discount_pct=1, finance_review_budget=1))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()
