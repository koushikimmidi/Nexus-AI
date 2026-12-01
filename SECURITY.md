# Security policy

NEXUS AI can connect to a real brokerage account, so security issues are taken seriously.

## Reporting a vulnerability

**Please do not open a public issue for security problems.** Instead, use GitHub's private reporting:
the repository's **Security** tab → **Report a vulnerability**. Include what you found, how to reproduce it, and
its impact. You will get an acknowledgement as soon as possible; please allow reasonable time for a fix before any
public disclosure.

In scope, for example:
- any way to place, modify or approve an order without passing the Risk Engine, the approval flow or the mode gates;
- authentication or session bypass on the dashboard or API;
- leakage of secrets (API keys, access tokens, TOTP secrets) into logs, responses or the frontend;
- tampering with append-only records (audit log, order events, risk decisions) going undetected.

## Supported versions

Only the latest commit on `main` is supported.

## Handling secrets as a user

- Keep all keys in `.env` only; it is git-ignored. Never commit it, paste it into issues, or share screenshots of it.
- Run `python scripts/secrets_scan.py --logs` before sharing logs or a fork.
- If a key leaks, rotate it at the provider immediately (see `docs/RUNBOOKS/secrets.md`).
- Keep the dashboard bound to `127.0.0.1`, or behind HTTPS (Caddy) with your password and TOTP on a VPS.
