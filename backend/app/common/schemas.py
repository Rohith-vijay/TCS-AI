from marshmallow import Schema, ValidationError, fields, validate, validates_schema

from app.auth.models import ROLES

ALL_ROLES = ROLES


def Money(**kw):
    """Money in/out as a 2-dp string ("12.50") so no float rounding reaches the client."""
    return fields.Decimal(places=2, as_string=True, validate=validate.Range(min=0), **kw)


def Search(**kw):
    return fields.String(validate=validate.Length(min=1, max=100), **kw)


class NonEmptySchema(Schema):
    @validates_schema
    def _not_empty(self, data, **_):
        if not data:
            raise ValidationError("Provide at least one field to update.")
