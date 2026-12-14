from flask import request
from flask_jwt_extended import get_jwt, jwt_required, unset_jwt_cookies
from flask_smorest import Blueprint

from app.common.permissions import require_roles
from app.common.schemas import ALL_ROLES
from app.extensions import limiter

from . import services
from .schemas import AcceptInviteSchema, LoginSchema, LogoutSchema, MeSchema, RegisterSchema, TokenSchema

blp = Blueprint("auth", __name__, url_prefix="/api/v1/auth", description="Authentication")


def _login_limit():
    from flask import current_app

    return current_app.config["LOGIN_RATE_LIMIT"]


@blp.post("/register")
@limiter.limit(_login_limit)
@blp.arguments(RegisterSchema)
@blp.response(201, TokenSchema)
def register(data):
    """Create an organization and its first admin user. Refresh token is set as an httpOnly cookie."""
    return services.token_response(services.register(data), 201)


@blp.post("/login")
@limiter.limit(_login_limit)
@blp.arguments(LoginSchema)
@blp.response(200, TokenSchema)
def login(data):
    """Access token in the body (keep it in memory); refresh token in an httpOnly cookie."""
    return services.token_response(services.login(data["email"], data["password"]))


@blp.post("/accept-invite")
@limiter.limit(_login_limit)
@blp.arguments(AcceptInviteSchema)
@blp.response(200, TokenSchema)
def accept_invite(data):
    """Set a password for an invited user; logs them in."""
    return services.token_response(services.accept_invite(data))


@blp.post("/refresh")
@jwt_required(refresh=True)
@blp.response(200, TokenSchema)
def refresh():
    """Uses the refresh cookie (+ X-CSRF-TOKEN header) or a refresh token in the Authorization header."""
    return services.refresh(get_jwt())


@blp.post("/logout")
@require_roles(*ALL_ROLES)
@blp.arguments(LogoutSchema, required=False)
@blp.response(204)
def logout(data):
    """Revokes the access token and the refresh token (cookie or body) and clears the cookie."""
    token = (data or {}).get("refresh_token") or request.cookies.get("refresh_token")
    services.logout(get_jwt(), token)
    from flask import make_response

    resp = make_response("", 204)
    unset_jwt_cookies(resp)
    return resp


@blp.get("/me")
@require_roles(*ALL_ROLES)
@blp.response(200, MeSchema)
def me():
    return services.me(get_jwt())
