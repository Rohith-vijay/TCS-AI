"""gunicorn -k eventlet -w 1 wsgi:app  (one eventlet worker; scale with more containers + Redis message_queue)."""
from app import create_app

app = create_app()
