#!/usr/bin/env bash
# Run on your Mac, from anywhere inside the repo. Deploys a COMMIT (never the working tree) to the a11y EC2 box.
#
#   A11Y_HOST=<elastic-ip-or-domain> deploy/deploy.sh <command> [ref]
#
#   setup            upload the deploy files and run the one-time server setup (Docker, swap, folders, cron)
#   build [ref]      build the 4 images for linux/amd64 from `git archive <ref>` (default HEAD), tag = short commit hash
#   ship <tag>       docker save | gzip | ssh docker load, one image at a time, skipping images already on the server
#   release <tag>    upload the deploy files from that tag's commit and switch the server to it (keeps the previous tag)
#   deploy [ref]     build + ship + release in one go
#   rollback         switch the server back to the previous tag
#   status           tags, containers, free -m, disk
#
# Env: A11Y_HOST (required), A11Y_KEY (default ~/Downloads/9D-POC.pem), A11Y_USER (default ubuntu)
set -euo pipefail

HOST="${A11Y_HOST:?set A11Y_HOST to the Elastic IP or domain of the server}"
KEY="${A11Y_KEY:-$HOME/Downloads/9D-POC.pem}"
USER_="${A11Y_USER:-ubuntu}"
SSH_OPTS=(-i "$KEY" -o StrictHostKeyChecking=accept-new -o ServerAliveInterval=30)
IMAGES=(a11y-api a11y-web a11y-web-worker a11y-docs-worker)

remote() { ssh "${SSH_OPTS[@]}" "$USER_@$HOST" "$@"; }
die() { echo "ERROR: $*" >&2; exit 1; }
repo_root() { git rev-parse --show-toplevel; }
tag_of() { git -C "$(repo_root)" rev-parse --short=10 "${1:-HEAD}^{commit}"; }

# Extract a commit into a fresh temp dir (no uncommitted or untracked files, no .env).
archive() { # <ref> -> prints dir
  local d; d="$(mktemp -d)"
  git -C "$(repo_root)" archive "$1" | tar -x -C "$d"
  echo "$d"
}

upload_bundle() { # <dir containing the extracted commit>
  local d="$1" s; s="$(mktemp -d)"
  [ -d "$d/deploy" ] || die "this commit has no deploy/ folder (commit the deploy files first)"
  mkdir -p "$s/infra/postgres"
  cp "$d/deploy/docker-compose.prod.yml" "$s/docker-compose.yml"
  cp "$d/deploy/Caddyfile" "$d/deploy/setup-server.sh" "$s/"
  cp "$d/deploy/env.production.example" "$s/.env.example"
  cp "$d/deploy/server/"*.sh "$s/"
  cp "$d/infra/postgres/01-roles.sh" "$s/infra/postgres/"
  cp "$d/infra/s3-init.sh" "$s/infra/"
  remote 'mkdir -p ~/a11y'
  COPYFILE_DISABLE=1 tar -C "$s" -cf - . | remote 'tar -C ~/a11y -xf - && chmod +x ~/a11y/*.sh'
  rm -rf "$s"
}

cmd_setup() {
  local ref="${1:-HEAD}" d; d="$(archive "$ref")"; trap 'rm -rf "$d"' RETURN
  upload_bundle "$d"
  remote 'sudo bash ~/a11y/setup-server.sh'
  echo "Setup finished. Fill in ~/a11y/.env on the server (see docs/DEPLOY-AWS.md), then run: deploy.sh deploy"
}

cmd_build() {
  local ref="${1:-HEAD}" tag d; tag="$(tag_of "$ref")"; d="$(archive "$ref")"; trap 'rm -rf "$d"' RETURN
  echo "Building $tag (linux/amd64) from a clean archive of $ref"
  ( cd "$d"
    docker buildx build --platform linux/amd64 --load -f infra/api.Dockerfile        -t "a11y-api:$tag" .
    docker buildx build --platform linux/amd64 --load -f infra/web.Dockerfile        -t "a11y-web:$tag" \
      --build-arg API_INTERNAL_URL=http://api:8000 .
    docker buildx build --platform linux/amd64 --load -f infra/web-worker.Dockerfile -t "a11y-web-worker:$tag" .
    docker buildx build --platform linux/amd64 --load -f infra/docs-worker.Dockerfile -t "a11y-docs-worker:$tag" . )
  for i in "${IMAGES[@]}"; do
    a="$(docker image inspect --format '{{.Architecture}}' "$i:$tag")"
    [ "$a" = amd64 ] || die "$i:$tag is $a, expected amd64"
  done
  echo "Built: ${IMAGES[*]} : $tag (all amd64)"
}

cmd_ship() {
  local tag="${1:?usage: ship <tag>}" i
  for i in "${IMAGES[@]}"; do
    docker image inspect "$i:$tag" >/dev/null 2>&1 || die "$i:$tag is not built locally (run build first)"
    if remote "docker image inspect $i:$tag >/dev/null 2>&1"; then echo "$i:$tag already on the server, skipping"; continue; fi
    echo "Shipping $i:$tag ..."
    docker save "$i:$tag" | gzip | remote 'gunzip | docker load'
  done
}

cmd_release() {
  local tag="${1:?usage: release <tag>}" d; d="$(archive "$tag")"; trap 'rm -rf "$d"' RETURN
  upload_bundle "$d"
  remote "~/a11y/release.sh $tag"
}

case "${1:-}" in
  setup)    shift; cmd_setup "$@" ;;
  build)    shift; cmd_build "$@" ;;
  ship)     shift; cmd_ship "$@" ;;
  release)  shift; cmd_release "$@" ;;
  deploy)   shift; ref="${1:-HEAD}"; t="$(tag_of "$ref")"; cmd_build "$ref"; cmd_ship "$t"; cmd_release "$t" ;;
  rollback) remote '~/a11y/release.sh --rollback' ;;
  status)   remote '~/a11y/release.sh --status' ;;
  *) sed -n 2,16p "$0"; exit 1 ;;
esac
