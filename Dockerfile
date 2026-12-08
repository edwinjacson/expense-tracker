# Small official Python base image. No pip installs are needed because the app uses only the standard library.
FROM python:3.12-slim

# Environment variables read by the app; ENV also makes them visible to anyone who inspects the image
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    EXPENSE_TRACKER_DB=/data/expenses.db \
    EXPENSE_TRACKER_HOST=0.0.0.0 \
    EXPENSE_TRACKER_PORT=8000

WORKDIR /app  # all following commands run inside /app

# Create an unprivileged user and a data folder it owns. Running as root inside containers is a security risk.
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /data \
    && chown appuser:appuser /data

COPY expense_tracker ./expense_tracker  # copy only the application package into the image

USER appuser  # every later command, and the running app, uses this non-root user

VOLUME ["/data"]  # database lives here, so it survives container rebuilds
EXPOSE 8000  # documents the port the app listens on

# Docker runs this periodically and marks the container unhealthy if the app stops answering
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=2).status == 200 else 1)"

CMD ["python", "-m", "expense_tracker", "serve"]  # start the web server
