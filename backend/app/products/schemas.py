from marshmallow import Schema, fields, validate

from app.common.pagination import PageArgsSchema
from app.common.schemas import Money, NonEmptySchema, Search

STATUSES = ("active", "inactive", "discontinued")


class CategorySchema(Schema):
    id = fields.UUID(dump_only=True)
    code = fields.String(required=True, validate=validate.Length(min=1, max=50))
    name = fields.String(required=True, validate=validate.Length(min=1, max=200))
    parent_id = fields.UUID(load_default=None, allow_none=True)
    created_at = fields.DateTime(dump_only=True)
    updated_at = fields.DateTime(dump_only=True)


class CategoryUpdateSchema(NonEmptySchema):
    code = fields.String(validate=validate.Length(min=1, max=50))
    name = fields.String(validate=validate.Length(min=1, max=200))
    parent_id = fields.UUID(allow_none=True)


class CategoryListArgsSchema(PageArgsSchema):
    parent_id = fields.UUID()
    q = Search()


class ProductSchema(Schema):
    id = fields.UUID(dump_only=True)
    sku = fields.String(required=True, validate=validate.Length(min=1, max=64))
    name = fields.String(required=True, validate=validate.Length(min=1, max=255))
    category_id = fields.UUID(load_default=None, allow_none=True)
    cost_price = Money(required=True)
    selling_price = Money(required=True)
    status = fields.String(load_default="active", validate=validate.OneOf(STATUSES))
    created_at = fields.DateTime(dump_only=True)
    updated_at = fields.DateTime(dump_only=True)


class ProductUpdateSchema(NonEmptySchema):
    sku = fields.String(validate=validate.Length(min=1, max=64))
    name = fields.String(validate=validate.Length(min=1, max=255))
    category_id = fields.UUID(allow_none=True)
    cost_price = Money()
    selling_price = Money()
    status = fields.String(validate=validate.OneOf(STATUSES))


class ProductListArgsSchema(PageArgsSchema):
    category_id = fields.UUID()
    status = fields.String(validate=validate.OneOf(STATUSES))
    q = Search(metadata={"description": "Search sku or name (case-insensitive substring)"})
