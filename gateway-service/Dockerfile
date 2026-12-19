FROM python:3.13-slim

WORKDIR /app

COPY shared /shared
COPY gateway-service/requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt

COPY gateway-service/app ./app

CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
