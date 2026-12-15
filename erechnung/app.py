"""Kleiner WSGI-Server für die E-Rechnung-Web-App.

Endpunkte
  GET  /                 Oberfläche (index.html, app.css, app.js)
  GET  /api/status       Version und verfügbare Validatoren
  POST /api/lesen        multipart: pdf                    -> Text, Vorschläge, SHA-256
  POST /api/pruefen      JSON: {daten, format}             -> berechnete Summen oder Fehler
  POST /api/export       multipart: pdf, daten, sha256, format[, sichtpruefung_bestaetigt]
                                                           -> Datei (XML, PDF oder ZIP)

Kein Rechnungsarchiv, keine Anmeldung, kein KI-Dienst. Die App ist für den
Betrieb hinter einem privaten Zugang (z. B. Tailscale Serve) gedacht.

Umgebungsvariablen
  ERECHNUNG_VALIDIERUNG   'pflicht' (Standard): Export nur nach bestandener Prüfung;
                          'aus': ohne Validator ausliefern (nur Entwicklung/Tests,
                          Antwort wird als ungeprüft gekennzeichnet).
"""

from __future__ import annotations

import json
import os
import sys
import traceback
from email.parser import BytesParser
from email.policy import HTTP

BASIS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASIS)

import pdf_zu_erechnung as kern  # noqa: E402
import validierung  # noqa: E402

MAX_BODY = kern.MAX_PDF_BYTES + 2 * 1024 * 1024
MAX_JSON = 1024 * 1024
STATISCH = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}
SICHERHEIT = [
    ("Content-Security-Policy",
     "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
     "frame-src blob:; object-src 'self' blob:; connect-src 'self'; base-uri 'none'; "
     "form-action 'self'; frame-ancestors 'none'"),
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
    ("X-Frame-Options", "DENY"),
    ("Cache-Control", "no-store"),
    ("Permissions-Policy", "camera=(), microphone=(), geolocation=()"),
]


class HttpFehler(Exception):
    def __init__(self, status: str, meldungen):
        self.status = status
        self.meldungen = [meldungen] if isinstance(meldungen, str) else list(meldungen)


def validierung_pflicht() -> bool:
    return os.environ.get("ERECHNUNG_VALIDIERUNG", "pflicht").strip().lower() != "aus"


def _antwort(start_response, status, body: bytes, ctype: str, extra=()):
    headers = [("Content-Type", ctype), ("Content-Length", str(len(body)))] + SICHERHEIT + list(extra)
    start_response(status, headers)
    return [body]


def _json(start_response, status, obj, extra=()):
    return _antwort(start_response, status, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                    "application/json; charset=utf-8", extra)


def _body_lesen(environ) -> bytes:
    try:
        laenge = int(environ.get("CONTENT_LENGTH") or 0)
    except ValueError:
        raise HttpFehler("400 Bad Request", "Ungültige Content-Length.")
    if laenge <= 0:
        raise HttpFehler("400 Bad Request", "Leere Anfrage.")
    if laenge > MAX_BODY:
        raise HttpFehler("413 Payload Too Large", "Die Anfrage ist zu groß (PDF höchstens 10 MiB).")
    daten = environ["wsgi.input"].read(laenge)
    if len(daten) != laenge:
        raise HttpFehler("400 Bad Request", "Unvollständige Anfrage.")
    return daten


def _multipart(environ) -> dict:
    ctype = environ.get("CONTENT_TYPE", "")
    if not ctype.lower().startswith("multipart/form-data") or "boundary=" not in ctype:
        raise HttpFehler("415 Unsupported Media Type", "Erwartet wird multipart/form-data.")
    body = _body_lesen(environ)
    nachricht = BytesParser(policy=HTTP).parsebytes(
        b"Content-Type: " + ctype.encode("latin-1") + b"\r\nMIME-Version: 1.0\r\n\r\n" + body)
    if not nachricht.is_multipart():
        raise HttpFehler("400 Bad Request", "Ungültiger multipart-Inhalt.")
    felder = {}
    for teil in nachricht.iter_parts():
        name = teil.get_param("name", header="content-disposition")
        if not name or name in felder:
            raise HttpFehler("400 Bad Request", "Ungültige oder doppelte Formularfelder.")
        felder[name] = teil.get_payload(decode=True) or b""
    return felder


def _json_body(environ) -> dict:
    if not environ.get("CONTENT_TYPE", "").lower().startswith("application/json"):
        raise HttpFehler("415 Unsupported Media Type", "Erwartet wird application/json.")
    body = _body_lesen(environ)
    if len(body) > MAX_JSON:
        raise HttpFehler("413 Payload Too Large", "Die Daten sind zu groß.")
    try:
        obj = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HttpFehler("400 Bad Request", "Ungültiges JSON.")
    if not isinstance(obj, dict):
        raise HttpFehler("400 Bad Request", "Erwartet wird ein JSON-Objekt.")
    return obj


def _feld_text(felder: dict, name: str, pflicht=True) -> str:
    wert = felder.get(name)
    if wert is None:
        if pflicht:
            raise HttpFehler("400 Bad Request", f"Feld '{name}' fehlt.")
        return ""
    try:
        return wert.decode("utf-8")
    except UnicodeDecodeError:
        raise HttpFehler("400 Bad Request", f"Feld '{name}' ist nicht UTF-8.")


def _post_erlaubt(environ):
    # Eigener Header erzwingt bei fremden Seiten einen CORS-Preflight, der nie
    # beantwortet wird. Damit lassen sich keine Exporte per fremdem Formular auslösen.
    if environ.get("HTTP_X_ERECHNUNG") != "1":
        raise HttpFehler("403 Forbidden", "Anfrage ohne gültige Kennung abgelehnt.")


def api_lesen(environ):
    felder = _multipart(environ)
    pdf = felder.get("pdf")
    if pdf is None:
        raise HttpFehler("400 Bad Request", "Es wurde keine PDF-Datei übertragen.")
    return kern.pdf_lesen(pdf)


def api_pruefen(environ):
    obj = _json_body(environ)
    fmt = obj.get("format", "zip")
    if fmt not in kern.FORMATE:
        raise HttpFehler("400 Bad Request", "Unbekanntes Format.")
    r = kern.pruefe_und_berechne(obj.get("daten"), fmt)
    return {"ok": True, "summen": kern.summen_als_text(r)}


def _validieren(art: str, inhalt: bytes) -> list[str]:
    try:
        ergebnisse = validierung.pruefen(inhalt, art)
    except validierung.ValidatorNichtVerfuegbar as e:
        if validierung_pflicht():
            raise HttpFehler("503 Service Unavailable",
                             [f"{e} Ohne bestandene Prüfung wird keine Datei ausgegeben."])
        return [f"{art}: nicht geprüft"]
    fehler = []
    for erg in ergebnisse:
        if not erg.gueltig:
            fehler.append(f"{art}: Prüfung mit {erg.werkzeug} fehlgeschlagen.")
            fehler.extend(erg.meldungen[:30])
    if fehler:
        raise HttpFehler("422 Unprocessable Entity",
                         ["Die erzeugte Datei ist nicht normkonform und wird nicht ausgegeben."] + fehler)
    return [f"{art}: gültig ({erg.werkzeug})" for erg in ergebnisse]


def api_export(environ, start_response):
    felder = _multipart(environ)
    pdf = felder.get("pdf")
    if pdf is None:
        raise HttpFehler("400 Bad Request", "Es wurde keine PDF-Datei übertragen.")
    kern.pdf_pruefen_grundlegend(pdf)
    sha = _feld_text(felder, "sha256").strip().lower()
    if sha != kern.sha256_hex(pdf):
        raise HttpFehler("409 Conflict", "Die Eingabedaten gehören nicht zu diesem PDF (SHA-256 stimmt nicht). "
                                         "Bitte das PDF erneut einlesen.")
    fmt = _feld_text(felder, "format")
    if fmt not in kern.FORMATE:
        raise HttpFehler("400 Bad Request", "Unbekanntes Format.")
    try:
        daten = json.loads(_feld_text(felder, "daten"))
    except json.JSONDecodeError:
        raise HttpFehler("400 Bad Request", "Ungültiges JSON in 'daten'.")
    bestaetigt = _feld_text(felder, "sichtpruefung_bestaetigt", pflicht=False) == "1"
    name, mime, inhalt = kern.exportieren(pdf, daten, fmt, sichtpruefung_bestaetigt=bestaetigt)

    status = []
    if fmt == "zip":
        import io
        import zipfile

        with zipfile.ZipFile(io.BytesIO(inhalt)) as zf:
            for n in zf.namelist():
                status += _validieren("xrechnung" if n.endswith(".xml") else "zugferd", zf.read(n))
    else:
        status += _validieren(fmt, inhalt)
    return _antwort(start_response, "200 OK", inhalt, mime, [
        ("Content-Disposition", f'attachment; filename="{name}"'),
        ("X-ERechnung-Validierung", "; ".join(status)),
    ])


def anwendung(environ, start_response):
    methode = environ.get("REQUEST_METHOD", "GET")
    pfad = environ.get("PATH_INFO", "/") or "/"
    try:
        if methode in ("GET", "HEAD") and pfad in STATISCH:
            datei, ctype = STATISCH[pfad]
            with open(os.path.join(BASIS, "static", datei), "rb") as fh:
                return _antwort(start_response, "200 OK", fh.read(), ctype)
        if methode == "GET" and pfad == "/api/status":
            return _json(start_response, "200 OK", {
                "version": kern.__version__,
                "validatoren": {"mustang": validierung.mustang_verfuegbar(),
                                "kosit": validierung.kosit_verfuegbar()},
                "validierung_pflicht": validierung_pflicht(),
                "einheiten": kern.EINHEITEN,
                "adress_schemata": kern.ADRESS_SCHEMATA,
                "leere_position": kern.neue_position(),
            })
        if pfad in ("/api/lesen", "/api/pruefen", "/api/export"):
            if methode != "POST":
                raise HttpFehler("405 Method Not Allowed", "Nur POST ist erlaubt.")
            _post_erlaubt(environ)
            if pfad == "/api/lesen":
                return _json(start_response, "200 OK", api_lesen(environ))
            if pfad == "/api/pruefen":
                return _json(start_response, "200 OK", api_pruefen(environ))
            return api_export(environ, start_response)
        raise HttpFehler("404 Not Found", "Nicht gefunden.")
    except HttpFehler as e:
        return _json(start_response, e.status, {"ok": False, "fehler": e.meldungen})
    except kern.ERechnungFehler as e:
        return _json(start_response, "422 Unprocessable Entity", {"ok": False, "fehler": e.meldungen})
    except Exception:
        # Keine Rechnungsinhalte ins Log, nur den Fehlerort.
        tb = traceback.extract_tb(sys.exc_info()[2])
        ort = f"{os.path.basename(tb[-1].filename)}:{tb[-1].lineno}" if tb else "?"
        print(f"Interner Fehler bei {methode} {pfad} ({sys.exc_info()[0].__name__} in {ort})", file=sys.stderr)
        return _json(start_response, "500 Internal Server Error",
                     {"ok": False, "fehler": ["Interner Fehler. Bitte erneut versuchen."]})


application = anwendung


if __name__ == "__main__":
    from wsgiref.simple_server import make_server

    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8501"))
    print(f"E-Rechnung Studio läuft auf http://{host}:{port}/")
    make_server(host, port, anwendung).serve_forever()
