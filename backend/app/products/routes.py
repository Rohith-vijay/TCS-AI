from flask.views import MethodView
from flask_smorest import Blueprint

from app.common.pagination import page_of
from app.common.permissions import require_roles
from app.common.schemas import ALL_ROLES
from app.common.tenant import get_or_404
from app.products.models import Category, Product

from . import services
from .schemas import (CategoryListArgsSchema, CategorySchema, CategoryUpdateSchema, ProductListArgsSchema,
                      ProductSchema, ProductUpdateSchema)

categories_blp = Blueprint("categories", __name__, url_prefix="/api/v1/categories", description="Categories")
products_blp = Blueprint("products", __name__, url_prefix="/api/v1/products", description="Products")
BLUEPRINTS = [categories_blp, products_blp]

catalog_writer = require_roles("admin", "inventory")


@categories_blp.route("")
class Categories(MethodView):
    @require_roles(*ALL_ROLES)
    @categories_blp.arguments(CategoryListArgsSchema, location="query")
    @categories_blp.response(200, page_of(CategorySchema))
    def get(self, args):
        return services.list_categories(args)

    @catalog_writer
    @categories_blp.arguments(CategorySchema)
    @categories_blp.response(201, CategorySchema)
    def post(self, data):
        return services.create_category(data)


@categories_blp.route("/<category_id>")
class CategoryById(MethodView):
    @require_roles(*ALL_ROLES)
    @categories_blp.response(200, CategorySchema)
    def get(self, category_id):
        return get_or_404(Category, category_id)

    @catalog_writer
    @categories_blp.arguments(CategoryUpdateSchema)
    @categories_blp.response(200, CategorySchema)
    def patch(self, data, category_id):
        return services.update_category(category_id, data)

    @catalog_writer
    @categories_blp.response(204)
    def delete(self, category_id):
        services.delete_category(category_id)


@products_blp.route("")
class Products(MethodView):
    @require_roles(*ALL_ROLES)
    @products_blp.arguments(ProductListArgsSchema, location="query")
    @products_blp.response(200, page_of(ProductSchema))
    def get(self, args):
        return services.list_products(args)

    @catalog_writer
    @products_blp.arguments(ProductSchema)
    @products_blp.response(201, ProductSchema)
    def post(self, data):
        return services.create_product(data)


@products_blp.route("/<product_id>")
class ProductById(MethodView):
    @require_roles(*ALL_ROLES)
    @products_blp.response(200, ProductSchema)
    def get(self, product_id):
        return get_or_404(Product, product_id)

    @catalog_writer
    @products_blp.arguments(ProductUpdateSchema)
    @products_blp.response(200, ProductSchema)
    def patch(self, data, product_id):
        return services.update_product(product_id, data)

    @catalog_writer
    @products_blp.response(204)
    def delete(self, product_id):
        services.delete_product(product_id)
