from flask_smorest import Blueprint

from app.common.permissions import require_roles

from . import services

blp = Blueprint("data_quality", __name__, url_prefix="/api/v1/data-quality", description="Data quality")
BLUEPRINTS = [blp]


@blp.get("")
@require_roles("admin", "inventory", "marketing", "finance", "analyst")
def data_quality():
    """Products missing cost/price, stale inventory (7+ days), rejected import rows, synthetic share."""
    return services.data_quality()


dash_blp = Blueprint("dashboard", __name__, url_prefix="/api/v1/analytics", description="Dashboard")
BLUEPRINTS.append(dash_blp)


@dash_blp.get("/dashboard")
@require_roles("admin", "marketing", "inventory", "finance", "store", "analyst")
def dashboard():
    """KPIs and series; each carries value_kind. Store users see their stores only."""
    from .dashboard import dashboard as build

    return build()
