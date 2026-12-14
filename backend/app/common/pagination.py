"""Rule 6: every list is paginated (page >= 1, 1 <= page_size <= 100)."""
import sqlalchemy as sa
from marshmallow import Schema, fields, validate

from app.extensions import db

MAX_PAGE_SIZE = 100


class PageArgsSchema(Schema):
    page = fields.Integer(load_default=1, validate=validate.Range(min=1))
    page_size = fields.Integer(load_default=20, validate=validate.Range(min=1, max=MAX_PAGE_SIZE))


_page_schemas: dict[str, type[Schema]] = {}


def page_of(item_schema: type[Schema]) -> type[Schema]:
    """Envelope schema {items, page, page_size, total} for item_schema (cached per class)."""
    name = f"{item_schema.__name__.removesuffix('Schema')}PageSchema"
    if name not in _page_schemas:
        _page_schemas[name] = type(name, (Schema,), {
            "items": fields.List(fields.Nested(item_schema)),
            "page": fields.Integer(),
            "page_size": fields.Integer(),
            "total": fields.Integer(),
        })
    return _page_schemas[name]


def paginate(stmt: sa.Select, page: int, page_size: int) -> dict:
    page_size = min(page_size, MAX_PAGE_SIZE)
    total = db.session.scalar(sa.select(sa.func.count()).select_from(stmt.order_by(None).subquery()))
    items = db.session.scalars(stmt.limit(page_size).offset((page - 1) * page_size)).all()
    return {"items": items, "page": page, "page_size": page_size, "total": total}
