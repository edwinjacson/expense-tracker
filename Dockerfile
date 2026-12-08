# Small official Python base image. No pip installs are needed because the app uses only the standard library.
FROM python:3.12-slim

# Version passed in at build time by scripts/push-dockerhub.ps1 (defaults to "dev" for local builds).
ARG VERSION=dev

# Standard OCI labels. Docker Hub and `docker inspect` show these.
LABEL org.opencontainers.image.title="expense-tracker" \
      org.opencontainers.image.description="Expense tracker with a web UI and JSON API, backed by SQLite." \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.url="https://hub.docker.com/r/edwinjacson/expense-tracker"

# Environment variables read by the app. ENV also makes them visible to anyone who inspects the image.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    EXPENSE_TRACKER_DB=/data/expenses.db \
    EXPENSE_TRACKER_HOST=0.0.0.0 \
    EXPENSE_TRACKER_PORT=8000

# All following instructions run inside /app.
WORKDIR /app

# Create an unprivileged user and a data folder it owns. Running as root inside containers is a security risk.
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /data \
    && chown appuser:appuser /data

# Copy only the application package into the image.
COPY expense_tracker ./expense_tracker

# Every later instruction, and the running app, uses this non-root user.
USER appuser

# The database lives here, so it survives container rebuilds.
VOLUME ["/data"]

# Documents the port the app listens on.
EXPOSE 8000

# Docker runs this periodically and marks the container unhealthy if the app stops answering.
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=2).status == 200 else 1)"

# Start the web server.
CMD ["python", "-m", "expense_tracker", "serve"]
