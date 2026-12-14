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
