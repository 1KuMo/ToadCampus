#!/usr/bin/env bash
# Install campus-sync on Arch Linux (or any Linux with Python 3.10+).
set -euo pipefail

cd "$(dirname "$0")"
PYTHON="${PYTHON:-python3}"

if ! command -v "$PYTHON" >/dev/null 2>&1; then
  echo "Erreur : $PYTHON introuvable. Installe python avec : sudo pacman -S python python-pip" >&2
  exit 1
fi

echo "==> Création de l'environnement virtuel .venv"
"$PYTHON" -m venv .venv
.venv/bin/python -m pip install --upgrade pip wheel >/dev/null
echo "==> Installation des dépendances Python"
.venv/bin/pip install -r requirements.txt

if [ ! -f .env ]; then
  cp .env.example .env
  echo "==> .env créé depuis .env.example"
fi
chmod 600 .env

mkdir -p data/raw data/normalized data/logs data/status
chmod 700 data browser_profile 2>/dev/null || true

echo "==> Installation de Chromium pour Playwright"
if ! .venv/bin/playwright install chromium; then
  cat >&2 <<'EOF'

Chromium n'a pas pu être installé. Vérifie le réseau, puis relance :
  .venv/bin/playwright install chromium

Sur Arch, si Chromium ne se lance pas, installe :
  sudo pacman -S --needed nss atk at-spi2-atk cups libdrm libxkbcommon \
    libxcomposite libxdamage libxfixes libxrandr libxshmfence mesa pango alsa-lib
EOF
fi

cat <<'EOF'

Installation terminée.

Étapes suivantes :
  1. Éditer .env (Proton Bridge, ICAL_URL, Boostcamp, jetons SoWeSign,
     webhook Discord) :
       chmod 600 .env && $EDITOR .env
  2. Vérifier l'environnement :
       .venv/bin/python sync.py doctor
  3. Première connexion Boostcamp / 2FA :
       .venv/bin/python sync.py boostcamp --login
  4. Synchroniser (mails, emploi du temps, devoirs, pointages, Discord) :
       .venv/bin/python sync.py all
  5. Rafraîchissement continu (optionnel) :
       .venv/bin/python sync.py watch

systemd : voir deploy/ et docs/ARCH_SETUP.md
EOF
