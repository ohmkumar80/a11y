#!/usr/bin/env bash
# Run on the server in ~/a11y.
#   ./release.sh <tag>        switch to already-loaded images tagged <tag> (the previous tag is kept for rollback)
#   ./release.sh --rollback   switch back to the previous tag
#   ./release.sh --status     show tags, containers and memory
# Database migrations run on every release and are NOT undone by a rollback (see docs/DEPLOY-AWS.md).
set -euo pipefail
cd "$(dirname "$0")" || exit 1
mkdir -p .release
IMAGES=(a11y-api a11y-web a11y-web-worker a11y-docs-worker)
DEV_MASTER_KEY="Q2OoEdjRtijEf6Bd8VUo4q6_2oBKlFXaQopiFpf0lgc="

die() { echo "ERROR: $*" >&2; exit 1; }
envval() { grep -E "^$1=" .env | tail -n1 | cut -d= -f2- || true; }

check_env() {
  [ -f .env ] || die ".env is missing (cp .env.example .env, then fill it in)"
  local k v
  for k in DOMAIN POSTGRES_SUPERUSER_PASSWORD A11Y_OWNER_PASSWORD A11Y_APP_PASSWORD A11Y_ADMIN_PASSWORD \
           JWT_SECRET A11Y_MASTER_KEYS S3_ACCESS_KEY S3_SECRET_KEY; do
    v="$(envval "$k")"
    [ -n "$v" ] || die "$k is empty in .env"
    case "$v" in *CHANGE_ME*) die "$k still has the CHANGE_ME placeholder in .env" ;; esac
  done
  [ "$(envval JWT_SECRET | wc -c)" -ge 33 ] || die "JWT_SECRET must be at least 32 characters"
  case "$(envval A11Y_MASTER_KEYS)" in "$DEV_MASTER_KEY"*) die "A11Y_MASTER_KEYS is the public development key" ;; esac
}

wait_healthy() {
  local s
  for _ in $(seq 1 60); do
    s="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' a11y-api-1 2>/dev/null || echo missing)"
    [ "$s" = healthy ] && return 0
    sleep 5
  done
  return 1
}

prune_old() {
  local cur prev img t
  cur="$(cat .release/current)"; prev="$(cat .release/previous 2>/dev/null || true)"
  for img in "${IMAGES[@]}"; do
    for t in $(docker images --format '{{.Tag}}' "$img"); do
      [ "$t" = "$cur" ] || [ "$t" = "$prev" ] || docker rmi "$img:$t" >/dev/null 2>&1 || true
    done
  done
  docker image prune -f >/dev/null
}

up() {
  check_env
  ./compose.sh up -d --remove-orphans
  if wait_healthy; then echo "API is healthy on $(cat .release/current)."; else
    echo "API did not become healthy in 5 minutes. Check: ./compose.sh logs --tail=100 api migrate" >&2
    echo "To go back: ./release.sh --rollback" >&2; exit 1
  fi
  prune_old
  ./compose.sh ps
}

case "${1:-}" in
  --status)
    echo "current:  $(cat .release/current 2>/dev/null || echo -)"
    echo "previous: $(cat .release/previous 2>/dev/null || echo -)"
    ./compose.sh ps; free -m; df -h / | tail -n1 ;;
  --rollback)
    [ -s .release/previous ] || die "no previous release recorded"
    cur="$(cat .release/current)"; prev="$(cat .release/previous)"
    for img in "${IMAGES[@]}"; do docker image inspect "$img:$prev" >/dev/null 2>&1 || die "image $img:$prev is gone"; done
    echo "$prev" > .release/current; echo "$cur" > .release/previous
    echo "Rolling back $cur -> $prev"; up ;;
  "" ) die "usage: release.sh <tag> | --rollback | --status" ;;
  *)
    tag="$1"
    for img in "${IMAGES[@]}"; do docker image inspect "$img:$tag" >/dev/null 2>&1 || die "image $img:$tag is not loaded on this server"; done
    if [ -s .release/current ] && [ "$(cat .release/current)" != "$tag" ]; then cp .release/current .release/previous; fi
    echo "$tag" > .release/current
    up ;;
esac
