import redis
from flask import Flask

from .celery_app import celery_init_app
from .common.errors import register_error_handlers
from .common.logging import init_logging
from .config import Config
from .extensions import api, cors, db, jwt, migrate


def create_app(config: type | object | None = None) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config or Config)

    from . import models  # noqa: F401  register all tables on db.metadata

    init_logging(app)
    db.init_app(app)
    migrate.init_app(app, db)
    jwt.init_app(app)
    api.init_app(app)
    cors.init_app(app, origins=app.config["CORS_ORIGINS"], expose_headers=["X-Request-ID"])
    app.extensions["redis"] = redis.Redis.from_url(
        app.config["REDIS_URL"], socket_connect_timeout=2, socket_timeout=2
    )
    celery_init_app(app)

    from .auth.routes import blp as auth_blp
    from .auth.services import register_jwt_callbacks
    from .common.routes import blp as health_blp

    register_jwt_callbacks(jwt)
    api.register_blueprint(health_blp)
    api.register_blueprint(auth_blp)

    from .analytics.routes import BLUEPRINTS as analytics_bps
    from .customers.routes import BLUEPRINTS as customer_bps
    from .imports.routes import BLUEPRINTS as import_bps
    from .inventory.routes import BLUEPRINTS as inventory_bps
    from .organizations.routes import BLUEPRINTS as org_bps
    from .products.routes import BLUEPRINTS as product_bps

    for bp in [*org_bps, *product_bps, *inventory_bps, *customer_bps, *import_bps, *analytics_bps]:
        api.register_blueprint(bp)

    register_error_handlers(app)
    return app
