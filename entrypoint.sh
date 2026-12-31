#!/usr/bin/env bash
set -e

# This script now runs as ROOT

export FLASK_APP=pyfedi.py

# 2. Ensure directories are writable by python user
mkdir -p /dev/shm/pyfedi /app/logs
chown -R python:python /dev/shm/pyfedi /app/logs 2>/dev/null || true

# 3. Run setup tasks (as root)
# Skip migrations for SQLite (used in testing)
if echo "$DATABASE_URL" | grep -q "^sqlite"; then
  echo "Skipping database migrations (SQLite testing mode)"
else
  echo "Running database migrations..."
  uv run flask db upgrade
fi

# echo "Populating community search..."
# python3 -m flask populate_community_search

# 4. Scheduled jobs (docker.cron), only when CRON=true. Run CRON=true on ONE
# container (the web one), never on celery or a second web replica, or every
# job runs once per container. supercronic runs as the python user and inherits
# this environment. Started after migrations so no job sees an old schema.
if [[ "${CRON:-}" == [YyTt1]* ]]; then
  echo "Starting supercronic (CRON=${CRON}) as user 'python'..."
  gosu python supercronic -quiet -no-reap /app/docker.cron &
fi

# 5. Drop privileges and run the main application as the 'python' user
# --no-sync: /app/.venv is root-owned (see entrypoint_celery.sh). This path
# happens to work without it because the root `flask db upgrade` above already
# re-synced -- but that step is skipped for SQLite, which would leave the
# python user to do the sync and fail. Be explicit rather than incidentally correct.
if [ "${FLASK_DEBUG:-}" = "1" ] && [ "${FLASK_ENV:-}" = "development" ]; then
  export FLASK_RUN_EXTRA_FILES=$(find app/templates app/static -type f | tr '\n' ':')
  echo "Starting flask development server as user 'python'..."
  # Use 'exec' to replace the shell process with the Flask process
  # Use 'gosu' to switch from root to the 'python' user
  exec gosu python uv run --no-sync flask run -h 0.0.0.0 -p 5000
else
  echo "Starting Gunicorn as user 'python'..."
  # Use 'exec' to replace the shell process with the Gunicorn process
  # Use 'gosu' to switch from root to the 'python' user
  exec gosu python uv run --no-sync gunicorn --config gunicorn.conf.py pyfedi:app
fi
