from flask_smorest import Blueprint

from app.common.pagination import page_of
from app.common.permissions import require_roles

from . import services
from .schemas import (CampaignArgsSchema, CampaignCreateSchema, CampaignDetailSchema, CampaignSchema,
                      DecisionSchema, RejectSchema)

blp = Blueprint("campaigns", __name__, url_prefix="/api/v1/campaigns", description="Campaigns and approvals")
BLUEPRINTS = [blp]

READERS = ("admin", "marketing", "finance", "inventory", "analyst")
# the action-specific role rules (and the finance-review rule) are enforced in services.transition
ACTORS = ("admin", "marketing", "finance")


@blp.get("")
@require_roles(*READERS)
@blp.arguments(CampaignArgsSchema, location="query")
@blp.response(200, page_of(CampaignSchema))
def list_campaigns(args):
    return services.list_campaigns(args)


@blp.post("")
@require_roles("admin", "marketing")
@blp.arguments(CampaignCreateSchema)
@blp.response(201, CampaignDetailSchema)
def create(data):
    """Create a draft campaign from recommendation ids."""
    return services.create(data)


@blp.get("/<campaign_id>")
@require_roles(*READERS)
@blp.response(200, CampaignDetailSchema)
def get(campaign_id):
    return services.detail(campaign_id)


@blp.post("/<campaign_id>/submit")
@require_roles(*ACTORS)
@blp.arguments(DecisionSchema)
@blp.response(200, CampaignDetailSchema)
def submit(data, campaign_id):
    return services.transition(campaign_id, "submit", data.get("comment"))


@blp.post("/<campaign_id>/approve")
@require_roles("admin", "finance")
@blp.arguments(DecisionSchema)
@blp.response(200, CampaignDetailSchema)
def approve(data, campaign_id):
    """Re-checks stock, reserves it, blocks overlapping approved campaigns (409)."""
    return services.transition(campaign_id, "approve", data.get("comment"))


@blp.post("/<campaign_id>/reject")
@require_roles("admin", "finance")
@blp.arguments(RejectSchema)
@blp.response(200, CampaignDetailSchema)
def reject(data, campaign_id):
    return services.transition(campaign_id, "reject", data["comment"])


@blp.post("/<campaign_id>/complete")
@require_roles(*ACTORS)
@blp.arguments(DecisionSchema)
@blp.response(200, CampaignDetailSchema)
def complete(data, campaign_id):
    """Ends the campaign and releases its reservations."""
    return services.transition(campaign_id, "complete", data.get("comment"))


@blp.post("/<campaign_id>/cancel")
@require_roles(*ACTORS)
@blp.arguments(DecisionSchema)
@blp.response(200, CampaignDetailSchema)
def cancel(data, campaign_id):
    return services.transition(campaign_id, "cancel", data.get("comment"))


@blp.get("/<campaign_id>/performance")
@require_roles(*READERS)
def performance(campaign_id):
    """Actual vs expected vs pre-period baseline for the campaign window (data up to the last sales day)."""
    return services.performance(campaign_id)
