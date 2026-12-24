#!/bin/bash
# Starts MySQL and the app together. If either stops, the container stops and the host
# starts a clean one. `demo-start.sh build` creates the database while the image is built.
set -euo pipefail

random() { python3 -c 'import secrets; print(secrets.token_hex(24))'; }
export HOME=/tmp DB_HOST=127.0.0.1 DB_PORT=3306 DB_NAME=margin_trading_db DB_USER=margindesk_app
root_password=$(random)
DB_PASSWORD=$(random)
export DB_PASSWORD

# New passwords at every start: nothing secret is stored in the image.
umask 077
init=$(mktemp)
echo "ALTER USER 'root'@'localhost' IDENTIFIED BY '$root_password';" > "$init"

if [ "${1:-}" = build ]; then
  mysqld --initialize-insecure
else
  echo "ALTER USER '$DB_USER'@'%' IDENTIFIED BY '$DB_PASSWORD';" >> "$init"
fi

mysqld --init-file="$init" &
mysql=$!
until MYSQL_PWD=$root_password mysql -h127.0.0.1 -uroot -e 'SELECT 1' > /dev/null 2>&1; do
  kill -0 $mysql
  sleep 0.5
done
rm "$init"

rebuild() { DB_ADMIN_USER=root DB_ADMIN_PASSWORD=$root_password /venv/bin/python scripts/init_db.py --drop; }

if [ "${1:-}" = build ]; then
  rebuild
  kill $mysql
  wait $mysql
  exit
fi

# A failed reset may leave no data, so it is retried well before Render's 60-second limit.
while sleep "${RESET_EVERY_SECONDS:-3600}"; do
  until rebuild; do
    echo "Reset failed; trying again in 15 seconds." >&2
    sleep 15
  done
done &

# Render is behind Cloudflare; without this, all visitors would share one rate limit.
export CLIENT_IP_HEADER=CF-Connecting-IP
SECRET_KEY=$(random) DEMO_LOGIN=1 COOKIE_SECURE=${COOKIE_SECURE:-1} TRUST_PROXY=1 DB_POOL_SIZE=8 \
  /venv/bin/gunicorn --bind "0.0.0.0:${PORT:-8000}" --workers 1 --threads 8 --timeout 120 \
  --worker-tmp-dir /dev/shm --access-logfile - run:app &
app=$!

trap 'kill $app $mysql' TERM INT
wait -n $app $mysql || true
kill $app $mysql 2> /dev/null || true
wait $app $mysql || true
exit 1
