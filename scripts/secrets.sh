#!/usr/bin/env bash
# Encrypted copy of .env for moving secrets between machines (laptop → VPS) and for off-site backup (spec §35).
# Uses SOPS with an age key: https://github.com/getsops/sops · https://github.com/FiloSottile/age
#
#   bash scripts/secrets.sh init       create your age key (if missing) and .sops.yaml with its public key
#   bash scripts/secrets.sh encrypt    .env → secrets/env.sops   (safe to commit: values are encrypted)
#   bash scripts/secrets.sh decrypt    secrets/env.sops → .env   (mode 600; refuses to overwrite without --force)
#   bash scripts/secrets.sh check      secrets/env.sops decrypts and has the same keys as .env
#
# The private key stays in ~/.config/sops/age/keys.txt (or $SOPS_AGE_KEY_FILE). Keep a copy OFF this machine
# (password manager): without it the encrypted file cannot be recovered. Never commit keys.txt.
set -euo pipefail
cd "$(dirname "$0")/.."
KEYS="${SOPS_AGE_KEY_FILE:-$HOME/.config/sops/age/keys.txt}"
ENC=secrets/env.sops
need() { command -v "$1" >/dev/null || { echo "$1 not installed (see the links at the top of this script)"; exit 2; }; }
sops_() { SOPS_AGE_KEY_FILE="$KEYS" sops --input-type dotenv --output-type dotenv "$@"; }

case "${1:-}" in
  init)
    need age-keygen
    if [ ! -f "$KEYS" ]; then
      mkdir -p "$(dirname "$KEYS")"; umask 077; age-keygen -o "$KEYS"
      echo "created $KEYS — back it up somewhere safe now"
    fi
    pub="$(age-keygen -y "$KEYS")"
    printf 'creation_rules:\n  - path_regex: secrets/.*\\.sops$\n    age: %s\n' "$pub" > .sops.yaml
    echo "wrote .sops.yaml for recipient $pub" ;;
  encrypt)
    need sops; [ -f .sops.yaml ] || { echo "run: bash scripts/secrets.sh init"; exit 2; }
    mkdir -p secrets
    sops_ --encrypt --filename-override "$ENC" .env > "$ENC.tmp" && mv "$ENC.tmp" "$ENC"
    echo "encrypted .env → $ENC" ;;
  decrypt)
    need sops
    if [ -f .env ] && [ "${2:-}" != "--force" ]; then echo ".env exists; pass --force to overwrite"; exit 1; fi
    umask 077; sops_ --decrypt "$ENC" > .env.tmp && mv .env.tmp .env && chmod 600 .env
    echo "decrypted $ENC → .env" ;;
  check)
    need sops
    diff <(sops_ --decrypt "$ENC" | grep -o '^[A-Z_][A-Z0-9_]*=' | sort) \
         <(grep -o '^[A-Z_][A-Z0-9_]*=' .env | sort) \
      && echo "ok: $ENC decrypts and matches the keys in .env" ;;
  *) sed -n '2,10p' "$0"; exit 2 ;;
esac
