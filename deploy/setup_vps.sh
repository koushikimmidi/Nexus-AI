#!/usr/bin/env bash
# One-time hardening + Docker install for a fresh Ubuntu 24.04 LTS VPS (spec §35; docs/RUNBOOKS/deploy_vps.md).
# Run as root ON THE VPS, after you can log in with your SSH key:
#   sudo bash deploy/setup_vps.sh <your-linux-username>
#
# Does: package updates + unattended security upgrades · creates the user (sudo, docker) · SSH: keys only, no root login
# (only if the user already has an authorized key, so you cannot lock yourself out) · ufw: allow 22/80/443 only ·
# fail2ban for sshd · chrony time sync (orders and audit timestamps depend on a correct clock) · Docker Engine +
# compose plugin from Docker's apt repo · daily Docker log/image cleanup. Idempotent: safe to run again.
set -euo pipefail
USER_NAME="${1:?usage: setup_vps.sh <linux-username>}"
[ "$(id -u)" -eq 0 ] || { echo "run as root (sudo)"; exit 1; }
. /etc/os-release
[ "${ID:-}" = "ubuntu" ] || echo "warning: written for Ubuntu 24.04, found ${PRETTY_NAME:-unknown}"
export DEBIAN_FRONTEND=noninteractive

echo "== packages"
apt-get update -q
apt-get upgrade -yq
apt-get install -yq ca-certificates curl gnupg ufw fail2ban chrony unattended-upgrades git jq
dpkg-reconfigure -fnoninteractive unattended-upgrades

echo "== user $USER_NAME"
id "$USER_NAME" >/dev/null 2>&1 || adduser --disabled-password --gecos "" "$USER_NAME"
usermod -aG sudo "$USER_NAME"

echo "== ssh"
AUTH="/home/$USER_NAME/.ssh/authorized_keys"
if [ ! -s "$AUTH" ] && [ -s /root/.ssh/authorized_keys ]; then
  install -d -m 700 -o "$USER_NAME" -g "$USER_NAME" "/home/$USER_NAME/.ssh"
  install -m 600 -o "$USER_NAME" -g "$USER_NAME" /root/.ssh/authorized_keys "$AUTH"
fi
if [ -s "$AUTH" ]; then
  cat > /etc/ssh/sshd_config.d/90-nexus.conf <<'EOF'
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
MaxAuthTries 3
EOF
  sshd -t && systemctl reload ssh
  echo "ssh: key-only login, root login off"
else
  echo "ssh: NOT hardened, $AUTH has no key yet. Add your public key, then run this script again."
fi

echo "== firewall"
ufw default deny incoming
ufw default allow outgoing
ufw allow 22/tcp
ufw allow 80/tcp
ufw allow 443/tcp
ufw allow 443/udp
ufw --force enable
# Docker publishes ports through its own iptables chain; the compose files bind every internal port to 127.0.0.1,
# so only Caddy's 80/443 are reachable from outside. Verify with: ss -tlnp | grep -v 127.0.0.1

echo "== fail2ban"
cat > /etc/fail2ban/jail.d/sshd.local <<'EOF'
[sshd]
enabled = true
maxretry = 5
findtime = 10m
bantime = 1h
EOF
systemctl enable --now fail2ban
systemctl restart fail2ban

echo "== time sync"
systemctl enable --now chrony
timedatectl set-timezone UTC   # the app converts to IST itself; keep the host on UTC
chronyc -a makestep >/dev/null || true

echo "== docker"
if ! command -v docker >/dev/null; then
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -q
  apt-get install -yq docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
usermod -aG docker "$USER_NAME"
systemctl enable --now docker
cat > /etc/cron.daily/docker-prune <<'EOF'
#!/bin/sh
docker image prune -af --filter "until=168h" >/dev/null 2>&1
docker builder prune -af --filter "until=168h" >/dev/null 2>&1
EOF
chmod +x /etc/cron.daily/docker-prune

echo
echo "done. Next (as $USER_NAME): clone the repo, restore .env (bash scripts/secrets.sh decrypt), set NEXUS_DOMAIN and"
echo "NEXUS_ACME_EMAIL, then: docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml up -d --build"
echo "Public IP of this server (register it as the static IP in the Kite developer console): $(curl -fsS https://api.ipify.org || echo unknown)"
