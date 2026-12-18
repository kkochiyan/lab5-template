FROM python:3.13-slim

WORKDIR /app

COPY shared /shared
COPY payment-service/requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt

COPY payment-service/app ./app
COPY payment-service/alembic.ini .
COPY payment-service/migrations ./migrations

CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8060"]
