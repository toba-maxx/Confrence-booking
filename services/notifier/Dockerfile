# Build from the repo root: docker build -f services/notifier/Dockerfile .
FROM python:3.12-slim
WORKDIR /app
ARG APP_VERSION=dev
ENV APP_VERSION=$APP_VERSION
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY services/notifier/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY services/notifier/ .
RUN useradd --create-home appuser
USER appuser
CMD ["python", "worker.py"]
