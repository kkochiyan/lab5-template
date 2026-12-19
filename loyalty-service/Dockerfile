FROM python:3.13-slim

WORKDIR /app

COPY shared /shared
COPY loyalty-service/requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt

COPY loyalty-service/app ./app
COPY loyalty-service/alembic.ini .
COPY loyalty-service/migrations ./migrations
COPY loyalty-service/seed.sql .

CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8050"]
