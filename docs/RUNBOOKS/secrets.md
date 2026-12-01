# Secrets

All secrets live in the git-ignored `.env` (CLAUDE.md). Never in code, logs, prompts, the frontend, or chat.

## Scan
```
python scripts/secrets_scan.py           # repo + built frontend
python scripts/secrets_scan.py --logs    # also every container's logs
```
Flags any `.env` secret value (variables ending KEY/SECRET/TOKEN/PASSWORD) found outside `.env`, and well-known
credential shapes (Anthropic, Telegram, AWS, GitHub tokens, private keys, age keys). It prints file:line and the
variable name, never the value. Run monthly and before sharing the repo with anyone.

## Encrypted copy of `.env` (SOPS + age)
Needed to move secrets to the VPS and to recover after losing the laptop. One-time: install
[sops](https://github.com/getsops/sops/releases) and [age](https://github.com/FiloSottile/age/releases), then:
```
bash scripts/secrets.sh init        # creates your age key (~/.config/sops/age/keys.txt) and .sops.yaml
bash scripts/secrets.sh encrypt     # .env → secrets/env.sops (encrypted, safe to commit)
bash scripts/secrets.sh check       # decrypts in memory and compares the variable names with .env
```
On the new machine: copy the age key file there (from your password manager), clone the repo, then
`bash scripts/secrets.sh decrypt`. **Back up the age key off the machine**: without it `env.sops` is unrecoverable.

## Rotation
| Secret | How | After rotating |
|---|---|---|
| `NEXUS_SECRET_KEY` | **Do not rotate casually**: it encrypts stored TOTP secrets and Kite tokens and signs sessions. Rotating makes the stored TOTP secret unreadable, so you would have to re-create your user and re-enrol the authenticator, and log in to Kite again. Only rotate if the key leaked. | Re-encrypt `.env` |
| `POSTGRES_PASSWORD` | `docker compose exec db psql -U nexus -c "ALTER USER nexus PASSWORD '<new>'"`, then update `.env` | `docker compose up -d` |
| Kite API secret | Regenerate in the Kite developer console | update `.env`, `docker compose up -d api worker marketdata`, log in again |
| Anthropic / FRED / Telegram token | Revoke and create a new one at the provider | update `.env`, `docker compose up -d api worker` |
| `NEXUS_METRICS_TOKEN` | any new random string | update the scraper |

After any rotation: `bash scripts/secrets.sh encrypt` so the encrypted copy matches.
