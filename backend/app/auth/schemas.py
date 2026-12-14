from marshmallow import Schema, fields, validate


class RegisterSchema(Schema):
    organization_name = fields.String(required=True, validate=validate.Length(min=2, max=200))
    email = fields.Email(required=True, validate=validate.Length(max=254))
    password = fields.String(required=True, load_only=True, validate=validate.Length(min=12, max=128))
    full_name = fields.String(load_default=None, validate=validate.Length(max=200))


class LoginSchema(Schema):
    email = fields.Email(required=True)
    password = fields.String(required=True, load_only=True, validate=validate.Length(max=128))


class AcceptInviteSchema(Schema):
    token = fields.String(required=True, validate=validate.Length(min=20, max=200))
    password = fields.String(required=True, load_only=True, validate=validate.Length(min=12, max=128))
    full_name = fields.String(load_default=None, validate=validate.Length(max=200))


class LogoutSchema(Schema):
    refresh_token = fields.String(load_default=None)


class TokenSchema(Schema):
    access_token = fields.String(required=True)
    refresh_token = fields.String(metadata={"description": "Not in the body: set as httpOnly cookie"})
    token_type = fields.String(dump_default="Bearer")
    csrf_token = fields.String(metadata={"description": "Send as X-CSRF-TOKEN on /auth/refresh and /auth/logout"})
    expires_in = fields.Integer()


class MeSchema(Schema):
    id = fields.UUID()
    email = fields.String()
    full_name = fields.String(allow_none=True)
    role = fields.String()
    organization_id = fields.UUID()
    organization_name = fields.String()
    store_ids = fields.List(fields.UUID())
    last_login_at = fields.DateTime(allow_none=True)
