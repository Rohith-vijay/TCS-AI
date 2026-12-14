from flask.views import MethodView
from flask_smorest import Blueprint

from app.common.pagination import page_of
from app.common.permissions import require_roles
from app.common.schemas import ALL_ROLES

from . import services
from .schemas import (AdjustmentResultSchema, AdjustmentSchema, InventoryListArgsSchema, InventorySchema,
                      InventoryUpdateSchema)

blp = Blueprint("inventory", __name__, url_prefix="/api/v1/inventory", description="Inventory")
BLUEPRINTS = [blp]

stock_editor = require_roles("admin", "inventory")


@blp.route("")
class InventoryList(MethodView):
    @require_roles(*ALL_ROLES)
    @blp.arguments(InventoryListArgsSchema, location="query")
    @blp.response(200, page_of(InventorySchema))
    def get(self, args):
        """All roles; store users see their stores only."""
        return services.list_inventory(args)

    @stock_editor
    @blp.arguments(InventorySchema)
    @blp.response(201, InventorySchema)
    def post(self, data):
        return services.create_inventory(data)


@blp.post("/adjustments")
@stock_editor
@blp.arguments(AdjustmentSchema)
@blp.response(201, AdjustmentResultSchema)
def adjust(data):
    return services.adjust(data)


@blp.route("/<inventory_id>")
class InventoryById(MethodView):
    @require_roles(*ALL_ROLES)
    @blp.response(200, InventorySchema)
    def get(self, inventory_id):
        return services.get_inventory(inventory_id)

    @stock_editor
    @blp.arguments(InventoryUpdateSchema)
    @blp.response(200, InventorySchema)
    def patch(self, data, inventory_id):
        return services.update_inventory(inventory_id, data)

    @stock_editor
    @blp.response(204)
    def delete(self, inventory_id):
        services.delete_inventory(inventory_id)
