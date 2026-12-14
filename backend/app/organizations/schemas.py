from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from marshmallow import Schema, ValidationError, fields, validate, validates_schema

from app.auth.models import ROLES
from app.common.pagination import PageArgsSchema


def _iana_tz(value: str) -> None:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValidationError("Unknown IANA timezone.")


class _NonEmpty(Schema):
    @validates_schema
    def _not_empty(self, data, **_):
        if not data:
            raise ValidationError("Provide at least one field to update.")


# ---------- organization ----------

class OrganizationSchema(Schema):
    id = fields.UUID(dump_only=True)
    name = fields.String()
    slug = fields.String(dump_only=True)
    is_active = fields.Boolean(dump_only=True)
    created_at = fields.DateTime(dump_only=True)


class OrganizationUpdateSchema(_NonEmpty):
    name = fields.String(validate=validate.Length(min=2, max=200))


# ---------- regions ----------

class RegionSchema(Schema):
    id = fields.UUID(dump_only=True)
    code = fields.String(required=True, validate=validate.Length(min=1, max=50))
    name = fields.String(required=True, validate=validate.Length(min=1, max=200))
    created_at = fields.DateTime(dump_only=True)
    updated_at = fields.DateTime(dump_only=True)


class RegionUpdateSchema(_NonEmpty):
    code = fields.String(validate=validate.Length(min=1, max=50))
    name = fields.String(validate=validate.Length(min=1, max=200))


# ---------- stores ----------

class StoreSchema(Schema):
    id = fields.UUID(dump_only=True)
    code = fields.String(required=True, validate=validate.Length(min=1, max=50))
    name = fields.String(required=True, validate=validate.Length(min=1, max=200))
    region_id = fields.UUID(load_default=None, allow_none=True)
    lat = fields.Float(load_default=None, allow_none=True, validate=validate.Range(-90, 90))
    lng = fields.Float(load_default=None, allow_none=True, validate=validate.Range(-180, 180))
    timezone = fields.String(load_default="UTC", validate=_iana_tz)
    is_active = fields.Boolean(load_default=True)
    created_at = fields.DateTime(dump_only=True)
    updated_at = fields.DateTime(dump_only=True)


class StoreUpdateSchema(_NonEmpty):
    code = fields.String(validate=validate.Length(min=1, max=50))
    name = fields.String(validate=validate.Length(min=1, max=200))
    region_id = fields.UUID(allow_none=True)
    lat = fields.Float(allow_none=True, validate=validate.Range(-90, 90))
    lng = fields.Float(allow_none=True, validate=validate.Range(-180, 180))
    timezone = fields.String(validate=_iana_tz)
    is_active = fields.Boolean()


class StoreListArgsSchema(PageArgsSchema):
    region_id = fields.UUID()
    is_active = fields.Boolean()


# ---------- users ----------

class UserSchema(Schema):
    id = fields.UUID()
    email = fields.String()
    full_name = fields.String(allow_none=True)
    role = fields.String()
    is_active = fields.Boolean()
    status = fields.String()  # invited | active | inactive
    store_ids = fields.List(fields.UUID())
    last_login_at = fields.DateTime(allow_none=True)
    invite_expires_at = fields.DateTime(allow_none=True)
    created_at = fields.DateTime()


class InviteSchema(Schema):
    email = fields.Email(required=True, validate=validate.Length(max=254))
    role = fields.String(required=True, validate=validate.OneOf(ROLES))
    full_name = fields.String(load_default=None, validate=validate.Length(max=200))
    store_ids = fields.List(fields.UUID(), load_default=list)

    @validates_schema
    def _store_role_needs_store(self, data, **_):
        if data.get("role") == "store" and not data.get("store_ids"):
            raise ValidationError({"store_ids": ["Store users need at least one store."]})


class UserUpdateSchema(_NonEmpty):
    role = fields.String(validate=validate.OneOf(ROLES))
    store_ids = fields.List(fields.UUID())
    is_active = fields.Boolean()


class UserListArgsSchema(PageArgsSchema):
    role = fields.String(validate=validate.OneOf(ROLES))
    q = fields.String(validate=validate.Length(min=1, max=100))
