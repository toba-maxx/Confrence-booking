# Build from the repo root: docker build -f services/locations/Dockerfile .
FROM python:3.12-slim
WORKDIR /app
ARG APP_VERSION=dev
ENV APP_VERSION=$APP_VERSION
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8000
COPY services/locations/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY services/locations/ .
COPY seed/ ./seed/
RUN useradd --create-home appuser
USER appuser
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/health')"
CMD ["sh", "-c", "gunicorn --bind 0.0.0.0:$PORT --workers 2 --access-logfile - 'app:create_app()'"]
