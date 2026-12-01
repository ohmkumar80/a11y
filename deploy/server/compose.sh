#!/usr/bin/env bash
# docker compose with the currently released image tag. Use this instead of plain `docker compose`.
cd "$(dirname "$0")" || exit 1
IMAGE_TAG="$(cat .release/current 2>/dev/null || echo none)"
export IMAGE_TAG
exec docker compose "$@"
