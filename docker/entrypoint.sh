#!/bin/sh

set -e

if [ "$(id -u)" -eq 0 ]; then
    data_directory=${DATA_DIRECTORY:-/data}
    mkdir -p "$data_directory"
    # Named volumes can retain ownership and modes from an earlier container image.
    # Repair the whole application data tree before dropping privileges so Django can
    # write databases, uploads, cache files, and collectstatic output consistently.
    chown -R app:app "$data_directory"
    chmod -R u+rwX "$data_directory"
    chown -R app:app /tmp/nginx
    exec gosu app "$0" "$@"
fi

echo "Configuring trusted proxy addresses..."
trusted_proxy_ips=${TRUSTED_PROXY_IPS:-127.0.0.1,::1}
# Invalid entries stop the start-up here, before migrations and static files, with a message that names the entry.
python /net_config.py trusted-proxies "$trusted_proxy_ips" > /tmp/trusted-proxies.conf
echo "Configuring network addresses..."
python /net_config.py listen > /tmp/nginx-listen.conf
python /net_config.py upstream > /tmp/nginx-upstream.conf
gunicorn_binds=$(python /net_config.py gunicorn-binds)
# Globbing is off while the list is split, because "[::1]:8000" is a valid glob pattern.
set -f
set --
for bind_address in $gunicorn_binds; do
    set -- "$@" --bind "$bind_address"
done
set +f
echo "Running database migrations..."
if ! python manage.py migrate --noinput; then
    # Maybe because of an external module that was just installed. Without one, this stops the start as well.
    EXTERNAL_MODULES=false python manage.py module abandon
    python manage.py migrate --noinput
fi
python manage.py create_initial_admin

echo "Collecting static files..."
python manage.py collectstatic --noinput

export DJANGO_ASGI_MODULE=openinvento.asgi:application

# Django sends USR2 to this script after modules were installed, updated or removed (modules/external_views.py).
restart=false
trap 'restart=true' USR2
export ENTRYPOINT_PID=$$
ENTRYPOINT_START=$(date +%s)
export ENTRYPOINT_START

echo "Starting Django..."
gunicorn \
    "$@" \
    --control-socket /tmp/gunicorn.ctl \
    --workers "${GUNICORN_WORKERS:-3}" \
    --worker-class uvicorn.workers.UvicornWorker \
    --access-logfile "-" \
    --error-logfile "-" \
    "${DJANGO_ASGI_MODULE}" &
backend_pid=$!

scheduler_pid=""
case "${ENABLE_TASK_SCHEDULER:-true}" in
    1|true|TRUE|yes|YES|on|ON)
        echo "Starting the daily task scheduler..."
        python manage.py run_daily_scheduler &
        scheduler_pid=$!
        ;;
    *)
        echo "The daily task scheduler is disabled."
        ;;
esac

echo "Starting nginx..."
nginx -g "daemon off;" &
nginx_pid=$!

# Whoever stops the container means it, also during a restart.
trap 'restart=false; kill "$backend_pid" "$nginx_pid" 2>/dev/null || true; if [ -n "$scheduler_pid" ]; then kill "$scheduler_pid" 2>/dev/null || true; fi' INT TERM EXIT

status=$?
while [ "$restart" = false ] && kill -0 "$backend_pid" 2>/dev/null && kill -0 "$nginx_pid" 2>/dev/null; do
    sleep 1
done

if [ "$restart" = true ]; then
    echo "Restarting..."
elif ! kill -0 "$backend_pid" 2>/dev/null; then
    wait "$backend_pid" || status=$?
else
    wait "$nginx_pid" || status=$?
fi

kill "$backend_pid" "$nginx_pid" 2>/dev/null || true
if [ -n "$scheduler_pid" ]; then
    kill "$scheduler_pid" 2>/dev/null || true
    wait "$scheduler_pid" 2>/dev/null || true
fi
wait "$backend_pid" "$nginx_pid" 2>/dev/null || true
# The same process starts again from the top, so the container keeps running.
[ "$restart" = false ] || exec "$0"
exit "$status"
