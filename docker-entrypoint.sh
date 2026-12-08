#!/bin/sh
# Container start-up script.
#
# Hosting platforms such as Railway mount volumes owned by root, which overrides the
# ownership set in the Dockerfile. So the container starts as root, hands the database
# folder to appuser, then drops to appuser before starting the app. The app never runs as root.
set -eu

# Railway, Render, Heroku and similar platforms say which port to listen on via $PORT.
export EXPENSE_TRACKER_PORT="${PORT:-${EXPENSE_TRACKER_PORT:-8000}}"

if [ "$(id -u)" = "0" ]; then
    db_path="${EXPENSE_TRACKER_DB:-/data/expenses.db}"
    db_dir="$(dirname "$db_path")"
    mkdir -p "$db_dir"
    chown appuser:appuser "$db_dir"
    # The database plus SQLite's side files (-journal, -wal, -shm), if they exist already.
    for f in "$db_path" "$db_path"-journal "$db_path"-wal "$db_path"-shm; do
        if [ -e "$f" ]; then chown appuser:appuser "$f"; fi
    done
    exec setpriv --reuid=appuser --regid=appuser --init-groups "$@"
fi

# Already non-root (for example `docker run --user ...`): just start the app.
exec "$@"
