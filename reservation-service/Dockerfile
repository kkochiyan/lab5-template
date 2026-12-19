FROM python:3.13-slim

WORKDIR /app

COPY shared /shared
COPY reservation-service/requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt

COPY reservation-service/app ./app
COPY reservation-service/alembic.ini .
COPY reservation-service/migrations ./migrations
COPY reservation-service/seed.sql .

CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8070"]
