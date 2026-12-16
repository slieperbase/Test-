# E-Rechnung Studio

Deutschsprachige Web-App, die aus **eigenen, bereits erzeugten PDF-Rechnungen** E-Rechnungen macht:

- **XRechnung 3.0** als UBL-2.1-XML (`urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0`)
- **ZUGFeRD 2 / Factur-X, Profil EN 16931** als Hybrid-PDF (PDF/A-3 mit eingebettetem CII-XML `factur-x.xml`)
- wahlweise beides als ZIP

Das Original wird nie überschrieben. Die App ist für den Aussteller der Rechnungen gedacht. Wenn jemand aus einer fremden Rechnung Daten ausliest, ist das keine formelle Berichtigung durch den Aussteller.

## Grundsätze

- Das PDF ist keine strukturierte Datenquelle. Nur eindeutig erkannte Kopffelder und Summen werden als **Vorschlag** übernommen und gelb markiert. Alles andere tragen Sie selbst ein. Nichts wird geraten. Käuferreferenz und Leitweg-ID werden nie vorbelegt.
- Die Summen werden mit `Decimal` aus den Positionen berechnet, je Steuersatz kaufmännisch gerundet und mit den Summen laut PDF verglichen. Bei einer Abweichung bricht die App mit einer verständlichen Meldung ab.
- Abgleich mit dem Sichtteil: Hat das PDF eine Textschicht, müssen Rechnungsnummer und Bruttobetrag darin vorkommen. Bei Scans ohne Textschicht verlangt die App eine ausdrückliche Bestätigung. OCR gibt es derzeit nicht, ebenso keine KI.
- Jede erzeugte Datei wird vor der Auslieferung validiert (Standard `ERECHNUNG_VALIDIERUNG=pflicht`). Ist sie ungültig oder fehlt der Validator, gibt die App **keine** Datei aus. Regeln werden nie abgeschaltet, um einen Export als gültig auszugeben.
- Hat das Ausgangs-PDF nicht eingebettete Schriften, lehnt die App den ZUGFeRD-Export mit einer klaren Meldung ab. Daraus ließe sich kein PDF/A-3 erzeugen. XRechnung bleibt möglich.
- Kein Rechnungsarchiv, keine Anmeldung, keine externen Dienste, keine automatische Zustellung. Das PDF wird beim Einlesen und beim Export erneut an den eigenen Server übertragen. Ein SHA-256-Wert bindet die Eingaben an genau dieses PDF.

## Unterstützter Umfang

Deutsche Standardrechnung (Typ 380) in EUR, Umsatzsteuer 7 % und/oder 19 % (Kategorie S) und SEPA-Überweisung (Code 58).
**Nicht** unterstützt: Gutschriften, Skonti, Rabatte und Zuschläge, Abschlags- und Schlussrechnungen, Steuerbefreiung, Reverse Charge, Kleinunternehmer und Fremdwährungen. Diese Fälle sollen erst nach passenden Testfällen dazukommen.

## Dateien

| Datei | Inhalt |
|---|---|
| `pdf_zu_erechnung.py` | Kern und CLI: Textextraktion (pypdf), Vorschläge, Datenmodell, Prüfung und Berechnung, UBL- und CII-Generator, Hybrid-PDF (`factur-x`), OutputIntent für PDF/A |
| `validierung.py` | Anbindung an Mustang (veraPDF und Schematron) und optional an den KoSIT-Validator, Auswertung der Prüfberichte |
| `app.py` | WSGI-Server: `GET /api/status`, `POST /api/lesen`, `POST /api/pruefen`, `POST /api/export` |
| `static/` | Oberfläche in drei Schritten, ohne Framework |
| `ressourcen/sRGB2014.icc` | sRGB-Profil des ICC für den PDF/A-OutputIntent (frei verteilbar, siehe LICENSE-Datei) |
| `Dockerfile`, `compose.yaml` | Ubuntu 24.04, Python, Java 21, Mustang 2.27.0 (Prüfsumme fest), Gunicorn, Nicht-Root, schreibgeschützt |
| `tests/` | pytest-Tests, synthetische Testrechnung, Browser-Test (Playwright) |
| `pruefung/` | Erzeugung der Prüfberichte, Einrichtung des KoSIT-Validators |
| `pruefberichte/` | Prüfberichte mit Versionsständen (nur synthetische Daten) |

## Starten

### Docker (empfohlen)

```bash
docker compose up -d --build
# Oberfläche: http://127.0.0.1:8501/  (nur lokal veröffentlicht)
```

Liegt der Build hinter einem Proxy mit eigener CA, kann man sie nur für den Build mitgeben. Sie landet nicht im Image:
`docker build --secret id=ca,src=/pfad/ca.crt -t erechnung-studio .`

### Lokal ohne Docker

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
# Validator: Java 17+ und Mustang-CLI von Maven Central
curl -fLO https://repo1.maven.org/maven2/org/mustangproject/Mustang-CLI/2.27.0/Mustang-CLI-2.27.0.jar
export ERECHNUNG_MUSTANG_JAR=$PWD/Mustang-CLI-2.27.0.jar
python3 app.py            # http://127.0.0.1:8501/
```

### CLI

```bash
python3 pdf_zu_erechnung.py lesen rechnung.pdf --json vorschlag.json   # Vorschläge
# vorschlag.json -> "daten" prüfen/ergänzen und als daten.json speichern
python3 pdf_zu_erechnung.py export rechnung.pdf --daten daten.json --format zip
python3 pdf_zu_erechnung.py export rechnung.pdf          # interaktiver Assistent
```

Die CLI überschreibt nichts. Existiert die Zieldatei schon oder zeigt sie auf das Original, bricht sie ab. Die CLI validiert nicht selbst. Prüfen Sie die Ausgabe mit `pruefung/pruefbericht.py` oder mit Mustang (`java -jar Mustang-CLI-2.27.0.jar --action validate --source <datei>`).

## Tests

```bash
pip install -r requirements-test.txt
ERECHNUNG_MUSTANG_JAR=/pfad/Mustang-CLI-2.27.0.jar python3 -m pytest -q
# Browser-Ablauf (Node + Playwright + Chromium):
ERECHNUNG_MUSTANG_JAR=... tests/e2e/ausfuehren.sh
BASIS_URL=http://127.0.0.1:8501/ tests/e2e/ausfuehren.sh   # gegen den laufenden Container
# Prüfbericht mit Versionsständen:
ERECHNUNG_MUSTANG_JAR=... python3 pruefung/pruefbericht.py pruefberichte/$(date +%F)
```

Abgedeckt sind Textextraktion und Vorschläge (auch mehrdeutige Werte), gemischte Steuersätze, Rundung, mehrdeutige Zahlen wie `1.250`, Summenabweichung, Pflichtfelder je Format, ungültige IBAN und USt-IdNr., XML-Escaping, CII gegen das Factur-X-XSD und ein echter Hybrid-Export mit `factur-x`, bei dem das XML wieder ausgelesen wird. Weitere Tests: nicht eingebettete Schriften, Scan ohne Textschicht, kaputte und fremde Dateien, Hash-Manipulation, ausgetauschtes PDF, manipulierte Summen, ungültiges JSON, doppelte Formularfelder, zu große Anfragen, Anfragen ohne Kennung (CSRF-Schutz), Überschreibschutz der CLI und Fehlerbehandlung ohne Datenleck. Mit Mustang kommen gültige Exporte und die Erkennung fehlerhafter XML- und PDF/A-Dateien dazu.

**Hinweis zur Auswertung:** Mustang endet auch bei ungültigen Dateien mit Exit-Code 0. Sein Gesamtstatus kann „valid“ lauten, obwohl der PDF/A-Teil ungültig ist. `validierung.py` wertet deshalb jeden Teilstatus einzeln aus. Ein Test sichert das ab.

## Validierung: Stand

Siehe `pruefberichte/2026-12-15/README.md`.

| Prüfung | Werkzeug | Stand |
|---|---|---|
| XRechnung-UBL: XSD und Schematron (EN 16931 und XRechnung 3.0) | Mustang 2.27.0 | gültig, 92 Regeln, 0 Fehler |
| Factur-X-CII: XSD (EN 16931) | factur-x 7.10 | gültig |
| Factur-X-CII: Schematron EN 16931 | Mustang 2.27.0 | gültig, 223 Regeln, 0 Fehler |
| Hybrid-PDF: PDF/A-3b | veraPDF 1.30.4 (in Mustang) | konform |
| Sichtteil und XML | eigener Abgleich (Rechnungsnummer, Brutto) und Summenvergleich | bestanden |
| **XRechnung mit der offiziellen KoSIT-Konfiguration** | KoSIT-Validator | **offen**, siehe unten |

**KoSIT:** In der Entwicklungsumgebung waren die GitHub-Release-Downloads der KoSIT nicht erreichbar. Auf dem Zielsystem:

```bash
pruefung/kosit_einrichten.sh /opt/kosit               # neuestes Release, oder Tag angeben
export ERECHNUNG_KOSIT_JAR=/opt/kosit/validationtool-standalone.jar
export ERECHNUNG_KOSIT_CONFIG=/opt/kosit/xrechnung-config
python3 -m pytest tests/test_validierung.py -q        # test_kosit_xrechnung_gueltig läuft dann mit
```

Welche Konfiguration passt, hängt vom Empfänger ab, zum Beispiel davon, welche XRechnung-Version ein Rechnungseingangsportal annimmt. Für den Container muss der Ordner zusätzlich eingebunden werden, siehe den auskommentierten Block in `compose.yaml`. Die Anbindung in `validierung.py` folgt der dokumentierten CLI des KoSIT-Validators, wurde aber noch **nicht** gegen ihn getestet.

## Private Bereitstellung auf einem VPS (Tailscale Serve)

Voraussetzungen: Docker mit Compose-Plugin und Tailscale. Der VPS muss im Tailnet angemeldet sein (`sudo tailscale up`).

```bash
git clone <repo> && cd <repo>/erechnung
docker compose up -d --build
curl -sf http://127.0.0.1:8501/api/status        # lokal prüfen
sudo tailscale serve --bg 8501                   # HTTPS nur im Tailnet
tailscale serve status
```

- **Kein** `tailscale funnel`. Port 8501 nicht in der Firewall freigeben. Compose veröffentlicht ihn nur auf `127.0.0.1`.
- Prüfen Sie den Zugriff von einem anderen Gerät im Tailnet unter `https://<vps-name>.<tailnet>.ts.net/`. Prüfen Sie auch, dass er von außerhalb **nicht** klappt. Erst danach gilt die Bereitstellung als erledigt.
- Keine Rechnungen, Zugangsdaten oder Exporte in Git, Logs oder Testartefakte. Die App protokolliert keine Rechnungsinhalte. Gunicorn schreibt kein Access-Log.

## Öffentliche Bereitstellung mit eigener Domain (Caddy, HTTPS und Login)

**Kurzweg:** `pruefung/vps_einrichten.sh` als sudo-Benutzer auf dem VPS ausführen. Das Skript richtet Docker, Firewall, Deploy-Key, `.env` mit Login, Start und die Prüfungen von außen in einem Durchgang ein.

Caddy übernimmt HTTPS (Let's Encrypt, automatisch erneuert) und einen Passwort-Login vor der gesamten Seite. Die App selbst ist weiterhin nur intern bzw. auf `127.0.0.1` erreichbar.

1. DNS: A-Eintrag (ggf. AAAA) `rechnung.deine-domain.de` → IP des VPS.
2. Firewall: nur 22 (SSH), 80 und 443 offen, z. B. `sudo ufw allow OpenSSH && sudo ufw allow 80,443/tcp && sudo ufw allow 443/udp && sudo ufw enable`.
3. Passwort-Hash erzeugen: `docker run --rm -it caddy:2.11 caddy hash-password` (langes Passwort, z. B. aus dem Passwortmanager).
4. `cp .env.beispiel .env`, die Werte eintragen und den Hash in **einfachen** Anführungszeichen setzen, dann `chmod 600 .env`.
5. Starten:
   ```bash
   docker compose -f compose.yaml -f compose.public.yaml up -d --build
   docker compose -f compose.yaml -f compose.public.yaml logs -f caddy   # Zertifikat abwarten
   ```
6. Prüfen: `https://rechnung.deine-domain.de` fragt nach dem Login. Ohne Login antwortet die Seite mit 401, und `http://` leitet auf `https://` um.

Getestet in der Entwicklungsumgebung mit `DOMAIN=localhost` (Caddys interne CA): Ohne Login und mit falschem Passwort kommt 401, mit Login 200, und HTTP wird mit 308 auf HTTPS umgeleitet. Der komplette Browser-Ablauf (XRechnung, ZUGFeRD und ZIP, jeweils validiert) läuft über Caddy (`E2E_BENUTZER=… E2E_PASSWORT=… BASIS_URL=https://… tests/e2e/ausfuehren.sh`). Ein echtes Let's-Encrypt-Zertifikat lässt sich erst auf dem VPS mit der echten Domain prüfen.

## Nächste Ausbaustufen

1. Vorlagen für wiederkehrende eigene PDFs, z. B. feste Verkäuferdaten
2. Strukturierte, regelbasierte Positionserkennung mit Markierung unsicherer Werte
3. Später gegebenenfalls lokale OCR

Vertrauliche PDFs gehen nur mit ausdrücklicher Freigabe an externe Dienste.
