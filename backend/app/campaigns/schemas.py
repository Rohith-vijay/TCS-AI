from marshmallow import Schema, fields, validate

from app.campaigns.models import CAMPAIGN_STATUSES
from app.common.pagination import PageArgsSchema
from app.common.schemas import Money


class CampaignCreateSchema(Schema):
    name = fields.String(required=True, validate=validate.Length(min=1, max=200))
    recommendation_ids = fields.List(fields.UUID(), required=True, validate=validate.Length(min=1, max=500))
    budget = Money()


class DecisionSchema(Schema):
    comment = fields.String(validate=validate.Length(max=2000), allow_none=True)


class RejectSchema(Schema):
    comment = fields.String(required=True, validate=validate.Length(min=1, max=2000))


class CampaignArgsSchema(PageArgsSchema):
    status = fields.String(validate=validate.OneOf(CAMPAIGN_STATUSES))


class ItemSchema(Schema):
    id = fields.UUID()
    product_id = fields.UUID()
    store_id = fields.UUID()
    sku = fields.String()
    product_name = fields.String()
    store_name = fields.String()
    recommendation_id = fields.UUID(allow_none=True)
    discount_pct = fields.Decimal(places=2, as_string=True)
    reserved_qty = fields.Integer()
    expected_units = fields.Decimal(places=3, as_string=True, allow_none=True)
    expected_revenue = fields.Decimal(places=2, as_string=True, allow_none=True)
    expected_margin = fields.Decimal(places=2, as_string=True, allow_none=True)
    value_kind = fields.String()


class ApprovalSchema(Schema):
    id = fields.UUID()
    stage = fields.String()
    decision = fields.String()
    comment = fields.String(allow_none=True)
    approver_user_id = fields.UUID(allow_none=True)
    decided_at = fields.DateTime()


class CampaignSchema(Schema):
    id = fields.UUID()
    name = fields.String()
    status = fields.String()
    objective = fields.String(allow_none=True)
    start_date = fields.Date()
    end_date = fields.Date()
    budget = fields.Decimal(places=2, as_string=True)
    needs_finance_review = fields.Boolean()
    max_discount_pct = fields.Decimal(places=2, as_string=True, allow_none=True)
    item_count = fields.Integer()
    expected_units = fields.Decimal(places=3, as_string=True)
    expected_revenue = fields.Decimal(places=2, as_string=True)
    expected_margin = fields.Decimal(places=2, as_string=True)
    value_kind = fields.String()
    created_by = fields.UUID(allow_none=True)
    created_at = fields.DateTime()
    updated_at = fields.DateTime()


class CampaignDetailSchema(CampaignSchema):
    items = fields.List(fields.Nested(ItemSchema))
    approvals = fields.List(fields.Nested(ApprovalSchema))
    allowed_actions = fields.List(fields.String())
