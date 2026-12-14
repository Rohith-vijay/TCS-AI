from marshmallow import Schema, ValidationError, fields, validate, validates

from app.common.pagination import PageArgsSchema
from app.common.schemas import NonEmptySchema, Search

# reasons a user may give; sale / reserve / release are written by the system only
USER_REASONS = ("receipt", "adjustment", "transfer")


class InventorySchema(Schema):
    id = fields.UUID(dump_only=True)
    store_id = fields.UUID(required=True)
    product_id = fields.UUID(required=True)
    sku = fields.String(dump_only=True)
    product_name = fields.String(dump_only=True)
    on_hand = fields.Integer(load_default=0, validate=validate.Range(min=0))
    reserved = fields.Integer(dump_only=True)
    available = fields.Integer(dump_only=True)
    reorder_level = fields.Integer(load_default=0, validate=validate.Range(min=0))
    stock_status = fields.String(dump_only=True)  # low | ok
    updated_at = fields.DateTime(dump_only=True)


class InventoryUpdateSchema(NonEmptySchema):
    """on_hand changes only through /inventory/adjustments (so every change has a StockMovement)."""
    reorder_level = fields.Integer(validate=validate.Range(min=0))


class InventoryListArgsSchema(PageArgsSchema):
    store_id = fields.UUID()
    product_id = fields.UUID()
    category_id = fields.UUID()
    stock_status = fields.String(validate=validate.OneOf(("low", "ok")))
    q = Search(metadata={"description": "Search product sku or name"})


class AdjustmentSchema(Schema):
    store_id = fields.UUID(required=True)
    product_id = fields.UUID(required=True)
    qty_delta = fields.Integer(required=True, validate=validate.Range(min=-1_000_000, max=1_000_000))
    reason = fields.String(required=True, validate=validate.OneOf(USER_REASONS))
    note = fields.String(load_default=None, validate=validate.Length(max=500))

    @validates("qty_delta")
    def _non_zero(self, value, **_):
        if value == 0:
            raise ValidationError("qty_delta must not be 0.")


class AdjustmentResultSchema(Schema):
    movement_id = fields.UUID()
    inventory = fields.Nested(InventorySchema)
