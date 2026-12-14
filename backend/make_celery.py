"""Celery worker entrypoint: celery -A make_celery worker -l info"""
from app import create_app

flask_app = create_app()
celery_app = flask_app.extensions["celery"]

import app.imports.tasks  # noqa: E402,F401  register tasks with the worker
import app.planner.tasks  # noqa: E402,F401
