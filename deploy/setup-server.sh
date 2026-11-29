#!/usr/bin/env bash
# One-time server setup. Run as root on a fresh Ubuntu 24.04 box (deploy.sh setup does this). Safe to re-run.
# Installs Docker, adds 2 GB swap, log rotation, the data folders and the daily backup cron.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run with sudo" >&2; exit 1; }
U="${A11Y_USER:-ubuntu}"; H="/home/$U"; A="$H/a11y"
export DEBIAN_FRONTEND=noninteractive

# --- Docker (official apt repository) ---
if ! command -v docker >/dev/null; then
  apt-get update -qq
  apt-get install -y -qq ca-certificates curl gnupg
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -qq
  apt-get install -y -qq docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
cat > /etc/docker/daemon.json <<'JSON'
{ "log-driver": "json-file", "log-opts": { "max-size": "10m", "max-file": "3" } }
JSON
systemctl enable --now docker
systemctl restart docker
usermod -aG docker "$U"

# --- 2 GB swap (a t3.small has 2 GiB of RAM) ---
if ! swapon --show=NAME --noheadings | grep -q '^/swapfile'; then
  [ -f /swapfile ] || { fallocate -l 2G /swapfile; chmod 600 /swapfile; mkswap /swapfile >/dev/null; }
  swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi
echo 'vm.swappiness=20' > /etc/sysctl.d/99-a11y.conf
sysctl -q --system

# --- app folders ---
install -d -o "$U" -g "$U" "$A" "$A/backups" "$A/.release" "$A/infra/postgres" \
  "$A/data" "$A/data/postgres" "$A/data/redis" "$A/data/caddy" "$A/data/caddy/data" "$A/data/caddy/config"
install -d -o 10001 -g 10001 "$A/data/s3"   # RustFS runs as uid 10001
if [ ! -f "$A/.env" ] && [ -f "$A/.env.example" ]; then
  install -o "$U" -g "$U" -m 600 "$A/.env.example" "$A/.env"
  echo "Created $A/.env with CHANGE_ME placeholders. Fill them in before the first release."
fi
chmod +x "$A"/*.sh 2>/dev/null || true

# --- daily backup, 21:00 UTC = 02:30 IST ---
echo "0 21 * * * $U $A/backup.sh >> $A/backups/backup.log 2>&1" > /etc/cron.d/a11y-backup
chmod 644 /etc/cron.d/a11y-backup

echo "Setup done. Docker: $(docker --version). Swap: $(swapon --show=SIZE --noheadings | head -n1)"
