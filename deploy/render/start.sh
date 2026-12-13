#!/bin/sh
# Start command for the Render web service (see render.yaml).
# The free plan has no pre-deploy step or shell, so setup runs here on each start.
# Every step is safe to repeat.
set -e
python manage.py migrate --noinput
python manage.py createcachetable

# First admin account, from DJANGO_SUPERUSER_USERNAME / _EMAIL / _PASSWORD.
# Skipped when unset; an existing username is left unchanged.
if [ -n "$DJANGO_SUPERUSER_USERNAME" ] && [ -n "$DJANGO_SUPERUSER_PASSWORD" ]; then
    python manage.py createsuperuser --noinput 2>&1 | grep -v "already taken" || true
fi

# Roles and their permissions; also puts superusers in the Super Admin role.
python manage.py seed_roles

exec gunicorn config.wsgi:application \
    --bind "0.0.0.0:${PORT:-8000}" \
    --workers "${WEB_CONCURRENCY:-2}" \
    --timeout 120 \
    --access-logfile -
