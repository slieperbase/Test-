#!/usr/bin/env bash
# Richtet E-Rechnung Studio öffentlich auf einem VPS ein (Ubuntu/Debian):
# Docker, Firewall, Code von GitHub (Deploy-Key), .env mit Login, Start, Tests.
#
# Aufruf als normaler Benutzer mit sudo-Rechten (nicht als root):
#   bash vps_einrichten.sh
# Erneut ausführbar: vorhandene Schritte werden übersprungen bzw. aktualisiert.
# Gibt keine Passwörter, Hashes oder privaten Schlüssel aus.
set -euo pipefail

REPO="git@github.com:slieperbase/Test-.git"
BRANCH="${BRANCH:-claude/nice-tesla-wu9uvj}"
ZIEL="${ZIEL:-$HOME/erechnung-studio}"
KEY="$HOME/.ssh/github_erechnung"

schritt() { printf '\n\033[1m== %s\033[0m\n' "$*"; }
ok()      { printf '  ok: %s\n' "$*"; }
warnung() { printf '  WARNUNG: %s\n' "$*"; }
abbruch() { printf '\nABBRUCH: %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -ne 0 ] || abbruch "Bitte nicht als root ausführen, sondern als Benutzer mit sudo (z. B. deploy)."

schritt "1/8 Voraussetzungen"
sudo -v || abbruch "Der Benutzer $(whoami) hat keine sudo-Rechte. Als root: usermod -aG sudo $(whoami)"
. /etc/os-release
case "${ID:-}" in ubuntu|debian) ok "System: $PRETTY_NAME" ;; *) abbruch "Nur Ubuntu/Debian werden unterstützt (gefunden: ${PRETTY_NAME:-?})." ;; esac
sudo apt-get update -qq
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq git curl ufw ca-certificates dnsutils >/dev/null
ok "git, curl, ufw installiert"

schritt "2/8 Docker"
if command -v docker >/dev/null && sudo docker compose version >/dev/null 2>&1; then
  ok "Docker vorhanden: $(sudo docker --version)"
else
  curl -fsSL https://get.docker.com | sudo sh >/dev/null
  ok "Docker installiert: $(sudo docker --version)"
fi
sudo systemctl enable --now docker >/dev/null 2>&1 || true
sudo docker compose version >/dev/null || abbruch "docker compose fehlt."

schritt "3/8 Firewall"
SSH_PORT="$(sudo sshd -T 2>/dev/null | awk '/^port /{print $2; exit}')"
SSH_PORT="${SSH_PORT:-22}"
sudo ufw allow "$SSH_PORT/tcp" comment 'SSH' >/dev/null
sudo ufw allow 80/tcp comment 'HTTP (Weiterleitung, Zertifikat)' >/dev/null
sudo ufw allow 443/tcp comment 'HTTPS' >/dev/null
sudo ufw allow 443/udp comment 'HTTP/3' >/dev/null
sudo ufw --force enable >/dev/null
ok "Offen: SSH ($SSH_PORT), 80, 443. Alles andere eingehend gesperrt."
echo "  Hinweis: Ist im IONOS-Kundenbereich eine Firewall aktiv, dort ebenfalls 80 und 443 freigeben."

schritt "4/8 Zugriff auf GitHub (Deploy-Key, nur lesen)"
mkdir -p "$HOME/.ssh" && chmod 700 "$HOME/.ssh"
if [ ! -f "$KEY" ]; then
  ssh-keygen -q -t ed25519 -N "" -C "erechnung-deploy@$(hostname)" -f "$KEY"
fi
ssh-keygen -F github.com >/dev/null 2>&1 || ssh-keyscan -t ed25519 github.com 2>/dev/null >> "$HOME/.ssh/known_hosts"
export GIT_SSH_COMMAND="ssh -i $KEY -o IdentitiesOnly=yes"
if ! git ls-remote "$REPO" >/dev/null 2>&1; then
  echo
  echo "  Bitte diesen ÖFFENTLICHEN Schlüssel bei GitHub eintragen:"
  echo "  github.com/slieperbase/Test- → Settings → Deploy keys → Add deploy key"
  echo "  (Titel beliebig, 'Allow write access' NICHT anhaken)"
  echo
  cat "$KEY.pub"
  echo
  until git ls-remote "$REPO" >/dev/null 2>&1; do
    read -r -p "  Eingetragen? Enter drücken zum Prüfen … " _
  done
fi
ok "GitHub-Zugriff funktioniert"

schritt "5/8 Code holen"
if [ -d "$ZIEL/.git" ]; then
  git -C "$ZIEL" fetch -q origin "$BRANCH"
  git -C "$ZIEL" checkout -q "$BRANCH"
  git -C "$ZIEL" merge -q --ff-only "origin/$BRANCH"
  ok "Aktualisiert: $ZIEL ($(git -C "$ZIEL" log -1 --format=%h))"
else
  git clone -q -b "$BRANCH" "$REPO" "$ZIEL"
  ok "Geklont nach $ZIEL ($(git -C "$ZIEL" log -1 --format=%h))"
fi
cd "$ZIEL/erechnung"

schritt "6/8 Domain und Login"
if [ -f .env ]; then
  ok ".env vorhanden, wird weiterverwendet (zum Neuanlegen: rm .env)"
  DOMAIN="$(sed -n 's/^DOMAIN=//p' .env)"
else
  read -r -p "  Domain (z. B. rechnung.meinefirma.de): " DOMAIN
  [[ "$DOMAIN" =~ ^[A-Za-z0-9.-]+\.[A-Za-z]{2,}$ ]] || abbruch "Ungültige Domain: $DOMAIN"
  read -r -p "  E-Mail für Let's Encrypt (Zertifikatshinweise): " MAIL
  [[ "$MAIL" == *@*.* ]] || abbruch "Ungültige E-Mail-Adresse."
  read -r -p "  Login-Benutzername für die Webseite: " BENUTZER
  [[ "$BENUTZER" =~ ^[A-Za-z0-9._-]{2,32}$ ]] || abbruch "Benutzername: 2–32 Zeichen, Buchstaben/Ziffern/._-"
  while true; do
    read -r -s -p "  Login-Passwort (mind. 12 Zeichen, wird nicht angezeigt): " PW1; echo
    read -r -s -p "  Passwort wiederholen: " PW2; echo
    [ "$PW1" = "$PW2" ] || { echo "  Passwörter stimmen nicht überein."; continue; }
    [ "${#PW1}" -ge 12 ] || { echo "  Bitte mindestens 12 Zeichen."; continue; }
    break
  done
  HASH="$(printf '%s\n' "$PW1" | sudo docker run --rm -i caddy:2.11 caddy hash-password 2>/dev/null)"
  unset PW1 PW2
  [[ "$HASH" == \$2* ]] || abbruch "Passwort-Hash konnte nicht erzeugt werden."
  umask 077
  printf "DOMAIN=%s\nACME_EMAIL=%s\nLOGIN_BENUTZER=%s\nLOGIN_HASH='%s'\n" "$DOMAIN" "$MAIL" "$BENUTZER" "$HASH" > .env
  unset HASH
  ok ".env geschrieben (nur für $(whoami) lesbar)"
fi

IP_DNS="$(dig +short A "$DOMAIN" | tail -n1)"
IP_HIER="$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="src"){print $(i+1); exit}}')"
if [ -z "$IP_DNS" ]; then
  warnung "$DOMAIN hat noch keinen A-Eintrag. Bei IONOS: A-Eintrag auf $IP_HIER setzen."
elif [ "$IP_DNS" != "$IP_HIER" ]; then
  warnung "$DOMAIN zeigt auf $IP_DNS, dieser Server hat $IP_HIER. Zertifikat klappt erst, wenn das übereinstimmt."
else
  ok "DNS: $DOMAIN → $IP_DNS"
fi

schritt "7/8 Bauen und starten (dauert beim ersten Mal einige Minuten)"
COMPOSE=(sudo docker compose -f compose.yaml -f compose.public.yaml)
"${COMPOSE[@]}" up -d --build --quiet-pull
for _ in $(seq 1 90); do
  [ "$(sudo docker inspect --format '{{.State.Health.Status}}' "$("${COMPOSE[@]}" ps -q erechnung)" 2>/dev/null)" = healthy ] && break
  sleep 2
done
curl -fsS --max-time 5 http://127.0.0.1:8501/api/status >/dev/null && ok "App läuft (intern)" || abbruch "App antwortet nicht. Log: ${COMPOSE[*]} logs erechnung"

schritt "8/8 Prüfungen von außen"
ZERT=0
for _ in $(seq 1 30); do
  CODE="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "https://$DOMAIN/" || true)"
  [ "$CODE" = 401 ] && { ZERT=1; break; }
  sleep 5
done
if [ "$ZERT" = 1 ]; then
  ok "https://$DOMAIN hat ein gültiges Zertifikat und verlangt einen Login (401 ohne Anmeldung)"
else
  warnung "https://$DOMAIN noch nicht erreichbar (zuletzt: ${CODE:-keine Antwort}). Meist DNS noch nicht aktiv."
  echo "  Caddy-Log: ${COMPOSE[*]} logs caddy | tail -30"
fi
REDIR="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "http://$DOMAIN/" || true)"
[ "$REDIR" = 308 ] && ok "http:// leitet auf https:// um" || warnung "HTTP-Weiterleitung: Status ${REDIR:-?}"
if sudo ss -tlnH | awk '{print $4}' | grep -Eq '(^|[^0-9.])(0\.0\.0\.0|\[::\]|\*):8501$'; then
  warnung "Port 8501 ist öffentlich gebunden – das sollte nicht sein!"
else
  ok "App-Port 8501 nur lokal gebunden"
fi

echo
echo "Fertig. Öffne https://$DOMAIN im Browser und melde dich an."
echo "Status/Logs:  cd $ZIEL/erechnung && ${COMPOSE[*]} ps | logs"
echo "Update:       bash $ZIEL/erechnung/pruefung/vps_einrichten.sh"
