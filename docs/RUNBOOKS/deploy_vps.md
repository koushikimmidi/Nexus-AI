# Deploying to a VPS

Why: live API orders need a **static IP registered with Zerodha** (NSE/INVG/67858 A.1–A.6; Zerodha "Static IP"
article, in force since 1 April 2026), and the machine must be up every trading day. A small VPS with a fixed public
IPv4 does both. See docs/COMPLIANCE_CHECKLIST.md for the sources. Paper trading does not need any of this.

## 1. Choose the server (your account, your payment)
- Ubuntu 24.04 LTS, 2 vCPU / 4 GB RAM / 40+ GB SSD is enough (TimescaleDB + 7 containers).
- A **static public IPv4** included (most VPS providers give one per server; some call it "reserved"/"elastic").
- A region in India (Mumbai/Bengaluru/Chennai) keeps latency to Zerodha low. Not required by the rules.
- A domain name (sub-domain is fine) for HTTPS; point an **A record** at the server IP.

## 2. Harden and install
From your laptop: `ssh root@<ip>` with your SSH key (set during server creation), then:
```bash
git clone <your repo> nexus-ai && cd nexus-ai
sudo bash deploy/setup_vps.sh <your-username>
```
It updates packages, enables unattended security upgrades, creates your user, turns off password and root SSH login
(only if a key is present), enables ufw (22/80/443 only), fail2ban and chrony, installs Docker, and prints the
server's public IP. Log out and back in as `<your-username>`.

## 3. Secrets and config
Copy your age key to the server (`~/.config/sops/age/keys.txt`, mode 600), then:
```bash
bash scripts/secrets.sh decrypt
```
Add to `.env`: `NEXUS_DOMAIN=nexus.example.com`, `NEXUS_ACME_EMAIL=you@example.com`. Keep `NEXUS_ENV` out of
`.env` (the prod override sets it). In the Kite developer console change the redirect URL to
`https://<NEXUS_DOMAIN>/api/kite/callback`.

## 4. Start
```bash
docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml up -d --build
docker compose exec api python -m app.cli create-user --username <you>   # first time only
```
Caddy obtains the TLS certificate automatically (needs ports 80/443 reachable and DNS pointing at the server).
Check: `https://<NEXUS_DOMAIN>/api/health`, sign in, System Health.
Verify nothing internal is exposed: `ss -tlnp | grep -v 127.0.0.1` should list only 22, 80 and 443.

Moving data from the laptop: take a backup there (`docker compose exec backup bash /scripts/backup.sh once`), copy
the `.dump` to the server's `backups/`, and follow [backups_restore.md](backups_restore.md) "Real recovery".

## 5. Static IP (before any live order)
1. Get the server's public IPv4: `curl -4 https://api.ipify.org`.
2. Kite developer console → Profile → IP whitelist → enter it as the **primary** IP. Optionally a secondary IP for
   redundancy (e.g. a second server).
3. Changes are limited to **once per calendar week**, so register the IP you will keep.
4. Make sure orders leave over **IPv4** if you registered an IPv4 address (Zerodha rejects orders from an
   unregistered IPv6). If the VPS has IPv6, either register it as the secondary IP or disable IPv6 egress for Docker
   (the default Docker bridge network is IPv4-only).
5. Do not share this IP with anyone outside your immediate family (spouse, dependent children, dependent parents);
   NEXUS uses it only for you.
6. Tick item 5 in docs/COMPLIANCE_CHECKLIST.md with the date.

## Updating
```bash
git pull
docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml up -d --build
```
Migrations run automatically (the `migrate` service) before api/worker start. Update outside market hours. A backup
is taken nightly; take one manually before larger updates.
