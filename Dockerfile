FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY verigate/ ./verigate/
COPY static/ ./static/

EXPOSE 8080

CMD ["sh", "-c", "uvicorn verigate.main:app --host 0.0.0.0 --port ${PORT:-8080}"]
