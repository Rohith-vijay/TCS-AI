from flask_jwt_extended import get_jwt, jwt_required
from flask_smorest import Blueprint

from . import services
from .schemas import AcceptInviteSchema, LoginSchema, LogoutSchema, MeSchema, RegisterSchema, TokenSchema

blp = Blueprint("auth", __name__, url_prefix="/api/v1/auth", description="Authentication")


@blp.post("/register")
@blp.arguments(RegisterSchema)
@blp.response(201, TokenSchema)
def register(data):
    """Create an organization and its first admin user."""
    return services.register(data)


@blp.post("/login")
@blp.arguments(LoginSchema)
@blp.response(200, TokenSchema)
def login(data):
    return services.login(data["email"], data["password"])


@blp.post("/accept-invite")
@blp.arguments(AcceptInviteSchema)
@blp.response(200, TokenSchema)
def accept_invite(data):
    """Set a password for an invited user; returns tokens (logged in)."""
    return services.accept_invite(data)


@blp.post("/refresh")
@jwt_required(refresh=True)
@blp.response(200, TokenSchema)
def refresh():
    return services.refresh(get_jwt())


@blp.post("/logout")
@jwt_required()
@blp.arguments(LogoutSchema, required=False)
@blp.response(204)
def logout(data):
    services.logout(get_jwt(), (data or {}).get("refresh_token"))


@blp.get("/me")
@jwt_required()
@blp.response(200, MeSchema)
def me():
    return services.me(get_jwt())
