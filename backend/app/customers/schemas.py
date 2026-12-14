import re

from marshmallow import Schema, ValidationError, fields, validate

from app.common.pagination import PageArgsSchema
from app.common.schemas import NonEmptySchema, Search

# Customers hold NO direct identifiers. Block obvious PII keys smuggled in via attributes.
PII_KEY = re.compile(r"(^|_)(name|first_?name|last_?name|full_?name|phone|mobile|tel|email|e_?mail|address|"
                     r"street|city|zip|postcode|postal|ssn|aadhaar|pan|passport|dob|birth_?date)($|_)",
                     re.IGNORECASE)
MAX_ATTR_KEYS = 50


def _attributes(value: dict) -> None:
    if len(value) > MAX_ATTR_KEYS:
        raise ValidationError(f"At most {MAX_ATTR_KEYS} attributes.")
    bad = sorted(k for k in value if PII_KEY.search(str(k)))
    if bad:
        raise ValidationError(f"Personal data is not allowed in attributes: {', '.join(bad)}.")
    for k, v in value.items():
        if isinstance(v, (dict, list)):
            raise ValidationError(f"Attribute '{k}' must be a scalar (string, number, boolean or null).")


class CustomerSchema(Schema):
    id = fields.UUID(dump_only=True)
    external_ref = fields.String(required=True, validate=validate.Length(min=1, max=128))
    marketing_consent = fields.Boolean(load_default=False)
    consent_updated_at = fields.DateTime(dump_only=True)
    home_store_id = fields.UUID(load_default=None, allow_none=True)
    attributes = fields.Dict(keys=fields.String(validate=validate.Length(min=1, max=64)),
                             load_default=dict, validate=_attributes)
    created_at = fields.DateTime(dump_only=True)
    updated_at = fields.DateTime(dump_only=True)


class CustomerUpdateSchema(NonEmptySchema):
    external_ref = fields.String(validate=validate.Length(min=1, max=128))
    marketing_consent = fields.Boolean()
    home_store_id = fields.UUID(allow_none=True)
    attributes = fields.Dict(keys=fields.String(validate=validate.Length(min=1, max=64)), validate=_attributes)


class CustomerListArgsSchema(PageArgsSchema):
    home_store_id = fields.UUID()
    marketing_consent = fields.Boolean()
    q = Search(metadata={"description": "Search external_ref"})
