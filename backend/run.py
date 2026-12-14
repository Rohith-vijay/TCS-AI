"""Local dev server with WebSocket support: python run.py  (Docker uses gunicorn -k eventlet)."""
import os

from app import create_app
from app.realtime import socketio

app = create_app()

if __name__ == "__main__":
    socketio.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "5000")), allow_unsafe_werkzeug=True)
