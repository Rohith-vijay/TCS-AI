from flask.views import MethodView
from flask_smorest import Blueprint

from app.common.pagination import page_of
from app.common.permissions import require_roles
from app.common.tenant import get_or_404
from app.customers.models import Customer

from . import services
from .schemas import CustomerListArgsSchema, CustomerSchema, CustomerUpdateSchema

blp = Blueprint("customers", __name__, url_prefix="/api/v1/customers", description="Customers (pseudonymous)")
BLUEPRINTS = [blp]

readers = require_roles("admin", "marketing", "analyst")
writers = require_roles("admin")


@blp.route("")
class Customers(MethodView):
    @readers
    @blp.arguments(CustomerListArgsSchema, location="query")
    @blp.response(200, page_of(CustomerSchema))
    def get(self, args):
        return services.list_customers(args)

    @writers
    @blp.arguments(CustomerSchema)
    @blp.response(201, CustomerSchema)
    def post(self, data):
        return services.create_customer(data)


@blp.route("/<customer_id>")
class CustomerById(MethodView):
    @readers
    @blp.response(200, CustomerSchema)
    def get(self, customer_id):
        return get_or_404(Customer, customer_id)

    @writers
    @blp.arguments(CustomerUpdateSchema)
    @blp.response(200, CustomerSchema)
    def patch(self, data, customer_id):
        return services.update_customer(customer_id, data)

    @writers
    @blp.response(204)
    def delete(self, customer_id):
        services.delete_customer(customer_id)
