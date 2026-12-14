"""Socket.IO connection handlers (JWT auth + rooms are added in the real-time phase)."""
from app.realtime import socketio


@socketio.on("connect")
def on_connect(auth=None):
    return True
