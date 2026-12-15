#!/usr/bin/env bash
# Lädt den offiziellen KoSIT-Validator (Maven Central) und die offizielle
# XRechnung-Validator-Konfiguration (GitHub-Release der KoSIT) herunter.
#
# Aufruf: pruefung/kosit_einrichten.sh <zielordner> [release-tag]
#   release-tag: z. B. release-2026-08-31 (Standard: neuestes Release)
#
# Danach:
#   export ERECHNUNG_KOSIT_JAR=<ziel>/validationtool-standalone.jar
#   export ERECHNUNG_KOSIT_CONFIG=<ziel>/xrechnung-config
# Die App und tests/test_validierung.py verwenden KoSIT dann automatisch.
#
# Hinweis: Welche Konfiguration "zum Empfängersystem passt", hängt vom
# Empfänger ab (z. B. XRechnung-Version, die ein Rechnungseingangsportal
# annimmt). Vor dem produktiven Einsatz mit dem Empfänger abgleichen.
set -euo pipefail
ZIEL="${1:?Zielordner angeben}"
TAG="${2:-}"
KOSIT_VERSION="${KOSIT_VERSION:-1.5.0}"
mkdir -p "$ZIEL"
cd "$ZIEL"

JAR="validationtool-${KOSIT_VERSION}-standalone.jar"
BASIS="https://repo1.maven.org/maven2/de/kosit/validationtool/${KOSIT_VERSION}"
curl -fsSL -o "$JAR" "$BASIS/$JAR"
curl -fsSL -o "$JAR.sha1" "$BASIS/$JAR.sha1"
echo "$(cat "$JAR.sha1")  $JAR" | sha1sum -c -
ln -sf "$JAR" validationtool-standalone.jar

API="https://api.github.com/repos/itplr-kosit/validator-configuration-xrechnung/releases"
if [ -n "$TAG" ]; then INFO="$(curl -fsSL "$API/tags/$TAG")"; else INFO="$(curl -fsSL "$API/latest")"; fi
URL="$(printf '%s' "$INFO" | python3 -c 'import json,sys; a=[x["browser_download_url"] for x in json.load(sys.stdin)["assets"] if x["name"].endswith(".zip")]; print(a[0])')"
NAME="$(basename "$URL")"
curl -fsSL -o "$NAME" "$URL"
rm -rf xrechnung-config && mkdir xrechnung-config
python3 -c 'import sys,zipfile; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])' "$NAME" xrechnung-config
test -f xrechnung-config/scenarios.xml

echo "KoSIT-Validator:  $JAR"
echo "Konfiguration:    $NAME"
echo "SHA-256 der Konfiguration (für den Prüfbericht):"
sha256sum "$NAME"
echo
echo "export ERECHNUNG_KOSIT_JAR=$PWD/validationtool-standalone.jar"
echo "export ERECHNUNG_KOSIT_CONFIG=$PWD/xrechnung-config"
