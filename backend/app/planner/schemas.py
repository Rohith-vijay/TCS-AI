from marshmallow import Schema, fields, validate

from app.campaigns.models import OBJECTIVES, REC_STATUSES
from app.common.pagination import PageArgsSchema
from app.common.schemas import Money


class GenerateSchema(Schema):
    objective = fields.String(required=True, validate=validate.OneOf(OBJECTIVES))
    budget = Money(required=True)
    start_date = fields.Date()
    end_date = fields.Date()
    store_ids = fields.List(fields.UUID(), load_default=list)
    category_id = fields.UUID(allow_none=True)
    segment_id = fields.UUID(allow_none=True, metadata={"description": "Target segment: stores where it has < 2% "
                                                                      "of sales are skipped"})


class JobSchema(Schema):
    run_id = fields.UUID()
    job_id = fields.UUID(metadata={"description": "Same id; progress at GET /jobs/{id} and job:* socket events"})
    status = fields.String()


class LatestResultSchema(Schema):
    run_id = fields.UUID()
    finished_at = fields.DateTime()
    version = fields.String(allow_none=True)
    result = fields.Dict(allow_none=True)
    metrics = fields.Dict(allow_none=True)


class RunSchema(Schema):
    id = fields.UUID()
    kind = fields.String()
    status = fields.String()
    params = fields.Dict()
    metrics = fields.Dict(allow_none=True)
    data_from = fields.Date(allow_none=True)
    data_to = fields.Date(allow_none=True)
    started_at = fields.DateTime(allow_none=True)
    finished_at = fields.DateTime(allow_none=True)
    created_at = fields.DateTime()


class RecArgsSchema(PageArgsSchema):
    run_id = fields.UUID()
    status = fields.String(validate=validate.OneOf(REC_STATUSES))
    store_id = fields.UUID()
    selected = fields.Boolean()


class RecommendationSchema(Schema):
    id = fields.UUID()
    run_id = fields.UUID()
    product_id = fields.UUID()
    store_id = fields.UUID()
    sku = fields.String()
    product_name = fields.String()
    store_name = fields.String()
    discount_pct = fields.Decimal(places=2, as_string=True)
    start_date = fields.Date()
    end_date = fields.Date()
    expected_units = fields.Decimal(places=3, as_string=True, allow_none=True)
    expected_revenue = fields.Decimal(places=2, as_string=True, allow_none=True)
    expected_margin = fields.Decimal(places=2, as_string=True, allow_none=True)
    discount_cost = fields.Float(allow_none=True)
    margin_pct = fields.Float(allow_none=True)
    available = fields.Float(allow_none=True)
    days_of_cover = fields.Float(allow_none=True)
    score = fields.Float(allow_none=True)
    value_kind = fields.String()
    status = fields.String()
    objective = fields.String(allow_none=True)
    selected = fields.Boolean()
    rank = fields.Integer(allow_none=True)
    reasons = fields.List(fields.String())
    explanation = fields.String(allow_none=True)
    policy_version = fields.Integer()
    input_snapshot = fields.Dict()


class SegmentSchema(Schema):
    id = fields.UUID()
    name = fields.String()
    method = fields.String()
    definition = fields.Dict()
    value_kind = fields.String()
    model_run_id = fields.UUID(allow_none=True)
    created_at = fields.DateTime()


class PolicySchema(Schema):
    version = fields.Integer(dump_only=True)
    min_margin_pct = fields.Decimal(places=2, as_string=True, required=True, validate=validate.Range(min=0, max=90))
    max_discount_pct = fields.Decimal(places=2, as_string=True, required=True, validate=validate.Range(min=1, max=90))
    safety_buffer_pct = fields.Decimal(places=2, as_string=True, required=True, validate=validate.Range(min=0, max=200))
    finance_review_discount_pct = fields.Decimal(places=2, as_string=True, required=True,
                                                 validate=validate.Range(min=0, max=90))
    finance_review_budget = Money(required=True)
    updated_at = fields.DateTime(dump_only=True)


class ForecastArgsSchema(Schema):
    store_id = fields.UUID(required=True)
    product_id = fields.UUID(required=True)
