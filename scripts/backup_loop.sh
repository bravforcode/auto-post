#!/bin/sh
set -eu

interval="${BACKUP_INTERVAL_SECONDS:-86400}"
while true; do
  python3 /app/backup_postgres.py
  sleep "$interval"
done
