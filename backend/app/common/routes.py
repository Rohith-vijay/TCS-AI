from flask.views import MethodView
from flask_smorest import Blueprint

from .services import health_status

blp = Blueprint("health", __name__, description="Service health")


@blp.route("/health")
class Health(MethodView):
    def get(self):
        result = health_status()
        status = 200 if all(v == "ok" for v in result.values()) else 503
        return result, status
