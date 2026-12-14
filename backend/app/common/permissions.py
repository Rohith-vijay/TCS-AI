from functools import wraps

from flask import abort
from flask_jwt_extended import get_jwt, verify_jwt_in_request

from app.auth.models import ROLES


def require_roles(*roles: str):
    """Require a valid access token whose role is one of `roles`. Admin is NOT implicit: list it."""
    unknown = set(roles) - set(ROLES)
    if not roles or unknown:
        raise ValueError(f"require_roles: unknown roles {sorted(unknown)}")

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            verify_jwt_in_request()
            if get_jwt().get("role") not in roles:
                abort(403, "You do not have permission to perform this action.")
            return fn(*args, **kwargs)

        wrapper._required_roles = roles  # lets tests prove every route declares its roles
        return wrapper

    return decorator
