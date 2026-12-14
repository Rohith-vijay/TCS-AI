import uuid

from app.common import audit
from app.common.db import commit_or_409
from app.common.pagination import paginate
from app.common.tenant import current_org_id, get_or_404, scoped
from app.common.types import utcnow
from app.customers.models import Customer
from app.extensions import db
from app.organizations.models import Store
from app.products.services import check_exists

DUP = "A customer with this external_ref already exists."


def list_customers(args: dict) -> dict:
    stmt = scoped(Customer).order_by(Customer.external_ref)
    for key in ("home_store_id", "marketing_consent"):
        if key in args:
            stmt = stmt.where(getattr(Customer, key) == args[key])
    if q := args.get("q"):
        stmt = stmt.where(Customer.external_ref.icontains(q, autoescape=True))
    return paginate(stmt, args["page"], args["page_size"])


def create_customer(data: dict) -> Customer:
    check_exists(Store, data.get("home_store_id"), "home_store_id")
    customer = Customer(id=uuid.uuid4(), organization_id=current_org_id(), consent_updated_at=utcnow(), **data)
    db.session.add(customer)
    audit.log("customer.create", customer, after=customer)
    commit_or_409(DUP)
    return customer


def update_customer(customer_id, data: dict) -> Customer:
    customer = get_or_404(Customer, customer_id)
    if "home_store_id" in data:
        check_exists(Store, data["home_store_id"], "home_store_id")
    before = audit.snapshot(customer)
    if "marketing_consent" in data and data["marketing_consent"] != customer.marketing_consent:
        customer.consent_updated_at = utcnow()
    for k, v in data.items():
        setattr(customer, k, v)
    audit.log("customer.update", customer, before=before, after=customer)
    commit_or_409(DUP)
    return customer


def delete_customer(customer_id) -> None:
    """Hard delete (erasure): sales keep their rows with customer_id NULL; memberships cascade."""
    customer = get_or_404(Customer, customer_id)
    audit.log("customer.delete", customer, before={"external_ref": customer.external_ref})
    db.session.delete(customer)
    db.session.commit()
