FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 FLASK_APP=app:create_app
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 5000
ENV SOCKETIO_ASYNC_MODE=eventlet
CMD ["sh", "-c", "flask db upgrade && gunicorn -k eventlet -w 1 -b 0.0.0.0:${PORT:-5000} --timeout 120 wsgi:app"]
