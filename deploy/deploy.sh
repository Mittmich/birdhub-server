#!/usr/bin/env bash
# Deploy a commit on the Lightsail instance. Run there by the deploy workflow:
#
#   bash deploy/deploy.sh <commit-sha>
#
# The checkout in ~/birdhub-server holds the server's own files, all ignored by
# git: .env, nginx/.htpasswd, nginx/self-signed.{crt,key}, db/ and uploads/.
# They are left alone; only tracked files change.
#
# The workflow feeds this script to bash over ssh's stdin. Everything is in
# main(), which runs on the last line, so bash has read the whole script before
# any command runs and no command can consume the rest of it.
set -euo pipefail

main() {

    SHA="${1:?usage: deploy.sh <commit-sha>}"
    APP_DIR="${APP_DIR:-$HOME/birdhub-server}"
    BACKUP_DIR="$APP_DIR/backups"
    KEEP_BACKUPS=14

    cd "$APP_DIR"

    if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
        echo "tracked files were changed on the instance; not deploying over them:" >&2
        git status --short --untracked-files=no >&2
        exit 1
    fi

    echo "== fetching $SHA"
    git fetch --quiet origin
    git checkout --quiet --detach "$SHA"

    echo "== backing up the database"
    mkdir -p "$BACKUP_DIR"
    if [ -f db/sql_app.db ]; then
        # db/ belongs to root (written by the container); sqlite's backup is
        # consistent even while the API is running.
        stamp="$(date +%Y%m%d-%H%M%S)"
        docker compose exec -T fastapi python -c \
            "import sqlite3; s=sqlite3.connect('/app/db/sql_app.db'); d=sqlite3.connect('/app/db/backup.db'); s.backup(d); d.close()" \
            </dev/null && sudo mv db/backup.db "$BACKUP_DIR/sql_app_$stamp.db" \
            || sudo cp db/sql_app.db "$BACKUP_DIR/sql_app_$stamp.db"
        sudo chown "$(id -u):$(id -g)" "$BACKUP_DIR/sql_app_$stamp.db"
        ls -1t "$BACKUP_DIR"/sql_app_*.db | tail -n +$((KEEP_BACKUPS + 1)) | xargs -r rm --
    fi

    echo "== building and restarting"
    docker compose up -d --build --remove-orphans

    echo "== waiting for the API"
    for _ in $(seq 30); do
        if curl -fsS -o /dev/null http://127.0.0.1:9000/docs; then
            docker image prune -f >/dev/null
            echo "== deployed $(git log -1 --format='%h %s')"
            exit 0
        fi
        sleep 2
    done
    echo "the API did not come up; last log lines:" >&2
    docker compose logs --tail 50 fastapi >&2
    exit 1
}

main "$@"
