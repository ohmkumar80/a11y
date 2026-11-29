#!/usr/bin/env bash
# Daily backup (cron, 02:30 IST). Keeps 7 days in ~/a11y/backups. Run by hand: ~/a11y/backup.sh
# Copies on the same disk do not protect against losing the instance: use EBS snapshots for that.
set -euo pipefail
cd "$(dirname "$0")" || exit 1
mkdir -p backups
ts="$(date +%Y%m%d-%H%M%S)"

# Database: a consistent dump, not a file copy of a running data directory.
./compose.sh exec -T postgres sh -c 'pg_dump -U postgres -d "$POSTGRES_DB" -Fc' > "backups/pg-$ts.dump.tmp"
[ -s "backups/pg-$ts.dump.tmp" ] || { echo "empty database dump" >&2; rm -f "backups/pg-$ts.dump.tmp"; exit 1; }
mv "backups/pg-$ts.dump.tmp" "backups/pg-$ts.dump"

# Customer files (read inside a container: RustFS files belong to uid 10001).
docker run --rm -v "$PWD/data/s3:/src:ro" -v "$PWD/backups:/out" caddy:2-alpine \
  tar czf "/out/s3-$ts.tar.gz" -C /src .

find backups -maxdepth 1 -type f \( -name 'pg-*.dump' -o -name 's3-*.tar.gz' \) -mtime +7 -delete
echo "$(date -Is) backup ok: pg-$ts.dump s3-$ts.tar.gz"
