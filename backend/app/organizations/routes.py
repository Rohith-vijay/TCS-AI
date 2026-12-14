from flask.views import MethodView
from flask_smorest import Blueprint

from app.common.pagination import PageArgsSchema, page_of
from app.common.permissions import require_roles
from app.common.schemas import ALL_ROLES
from app.common.tenant import get_or_404
from app.organizations.models import Region, Store

from . import services
from .schemas import (InviteSchema, OrganizationSchema, OrganizationUpdateSchema, RegionSchema,
                      RegionUpdateSchema, StoreListArgsSchema, StoreSchema, StoreUpdateSchema, UserSchema,
                      UserListArgsSchema, UserUpdateSchema)

org_blp = Blueprint("organizations", __name__, url_prefix="/api/v1/organizations", description="Organization")
regions_blp = Blueprint("regions", __name__, url_prefix="/api/v1/regions", description="Regions")
stores_blp = Blueprint("stores", __name__, url_prefix="/api/v1/stores", description="Stores")
users_blp = Blueprint("users", __name__, url_prefix="/api/v1/users", description="User administration")
BLUEPRINTS = [org_blp, regions_blp, stores_blp, users_blp]

admin_only = require_roles("admin")


@org_blp.route("/me")
class MyOrganization(MethodView):
    decorators = [admin_only]

    @org_blp.response(200, OrganizationSchema)
    def get(self):
        return services.get_my_org()

    @org_blp.arguments(OrganizationUpdateSchema)
    @org_blp.response(200, OrganizationSchema)
    def patch(self, data):
        return services.update_my_org(data)


# ---------- regions (admin) ----------

@regions_blp.route("")
class Regions(MethodView):
    decorators = [admin_only]

    @regions_blp.arguments(PageArgsSchema, location="query")
    @regions_blp.response(200, page_of(RegionSchema))
    def get(self, args):
        return services.list_regions(args["page"], args["page_size"])

    @regions_blp.arguments(RegionSchema)
    @regions_blp.response(201, RegionSchema)
    def post(self, data):
        return services.create_region(data)


@regions_blp.route("/<region_id>")
class RegionById(MethodView):
    decorators = [admin_only]

    @regions_blp.response(200, RegionSchema)
    def get(self, region_id):
        return get_or_404(Region, region_id)

    @regions_blp.arguments(RegionUpdateSchema)
    @regions_blp.response(200, RegionSchema)
    def patch(self, data, region_id):
        return services.update_region(region_id, data)

    @regions_blp.response(204)
    def delete(self, region_id):
        services.delete_region(region_id)


# ---------- stores (read: all roles, scoped; write: admin) ----------

@stores_blp.route("")
class Stores(MethodView):
    @require_roles(*ALL_ROLES)
    @stores_blp.arguments(StoreListArgsSchema, location="query")
    @stores_blp.response(200, page_of(StoreSchema))
    def get(self, args):
        return services.list_stores(args)

    @admin_only
    @stores_blp.arguments(StoreSchema)
    @stores_blp.response(201, StoreSchema)
    def post(self, data):
        return services.create_store(data)


@stores_blp.route("/<store_id>")
class StoreById(MethodView):
    @require_roles(*ALL_ROLES)
    @stores_blp.response(200, StoreSchema)
    def get(self, store_id):
        return get_or_404(Store, store_id)

    @admin_only
    @stores_blp.arguments(StoreUpdateSchema)
    @stores_blp.response(200, StoreSchema)
    def patch(self, data, store_id):
        return services.update_store(store_id, data)

    @admin_only
    @stores_blp.response(204)
    def delete(self, store_id):
        services.delete_store(store_id)


# ---------- users (admin) ----------

@users_blp.post("/invite")
@admin_only
@users_blp.arguments(InviteSchema)
@users_blp.response(201, UserSchema)
def invite(data):
    return services.invite_user(data)


@users_blp.patch("/<user_id>")
@admin_only
@users_blp.arguments(UserUpdateSchema)
@users_blp.response(200, UserSchema)
def update_user(data, user_id):
    return services.update_user(user_id, data)


@users_blp.get("")
@admin_only
@users_blp.arguments(UserListArgsSchema, location="query")
@users_blp.response(200, page_of(UserSchema))
def list_users(args):
    return services.list_users(args)
