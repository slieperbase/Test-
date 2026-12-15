#!/usr/bin/env bash
# Startet die App mit Pflichtvalidierung (Mustang) und führt den Browser-Test aus.
# Voraussetzungen: Python-Abhängigkeiten, fpdf2, Node mit Playwright/Chromium,
# ERECHNUNG_MUSTANG_JAR gesetzt. Mit BASIS_URL=http://127.0.0.1:8501/ wird stattdessen
# eine laufende Instanz (z. B. der Container) getestet.
set -euo pipefail
cd "$(dirname "$0")/../.."
PORT="${PORT:-8599}"
AUSGABE="$(mktemp -d)"
python3 - "$AUSGABE" <<'EOF'
import json, sys
sys.path.insert(0, "tests")
import testdaten as t
ziel = sys.argv[1]
open(f"{ziel}/testrechnung.pdf", "wb").write(t.rechnung_pdf())
open(f"{ziel}/scan.pdf", "wb").write(t.scan_pdf())
json.dump(t.daten(), open(f"{ziel}/daten.json", "w"), ensure_ascii=False)
EOF
if [ -n "${BASIS_URL:-}" ]; then
  # Bereits laufende Instanz testen, z. B. den Docker-Container
  node tests/e2e/browser_ablauf.cjs "$BASIS_URL" "$AUSGABE/testrechnung.pdf" "$AUSGABE/scan.pdf" "$AUSGABE"
  echo "Ausgaben und Screenshots: $AUSGABE"
  exit 0
fi
: "${ERECHNUNG_MUSTANG_JAR:?ERECHNUNG_MUSTANG_JAR setzen}"
ERECHNUNG_VALIDIERUNG=pflicht gunicorn --bind "127.0.0.1:$PORT" --workers 2 --timeout 300 app:application \
  >"$AUSGABE/server.log" 2>&1 &
SERVER=$!
trap 'kill $SERVER 2>/dev/null || true' EXIT
for _ in $(seq 1 50); do curl -sf "http://127.0.0.1:$PORT/api/status" >/dev/null && break; sleep 0.2; done
node tests/e2e/browser_ablauf.cjs "http://127.0.0.1:$PORT/" "$AUSGABE/testrechnung.pdf" "$AUSGABE/scan.pdf" "$AUSGABE"
echo "Ausgaben und Screenshots: $AUSGABE"
