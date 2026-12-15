#!/usr/bin/env python3
"""Erzeugt Testexporte aus der synthetischen Testrechnung, prüft sie mit allen
eingerichteten Validatoren und schreibt Berichte samt Versionsständen.

Aufruf: python3 pruefung/pruefbericht.py <zielordner>
Nur synthetische Testdaten – niemals mit echten Rechnungen verwenden.
"""

import datetime as dt
import hashlib
import os
import platform
import re
import subprocess
import sys
from importlib.metadata import version

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HIER))
sys.path.insert(0, os.path.join(os.path.dirname(HIER), "tests"))

import pdf_zu_erechnung as k  # noqa: E402
import testdaten as t  # noqa: E402
import validierung as v  # noqa: E402


def java_version():
    try:
        r = subprocess.run([os.environ.get("ERECHNUNG_JAVA", "java"), "-version"], capture_output=True, text=True)
        return next((z for z in r.stderr.splitlines() if "version" in z), "?").strip()
    except OSError:
        return "nicht installiert"


def main(ziel):
    os.makedirs(ziel, exist_ok=False)
    pdf = t.rechnung_pdf()
    exporte = {}
    for fmt in ("xrechnung", "zugferd"):
        name, _m, inhalt = k.exportieren(pdf, t.daten(), fmt)
        exporte[fmt] = (name, inhalt)
        with open(os.path.join(ziel, name), "wb") as fh:
            fh.write(inhalt)

    zeilen = [f"# Prüfbericht {dt.date.today().isoformat()}", "",
              "Synthetische Testrechnung `RE-2026-0042` (tests/testdaten.py), keine echten Daten.", "",
              "## Versionen", "",
              f"- E-Rechnung Studio {k.__version__}, Python {platform.python_version()}",
              f"- pypdf {version('pypdf')}, factur-x {version('factur-x')}, lxml {version('lxml')}",
              f"- Java: {java_version()}"]
    if v.mustang_verfuegbar():
        zeilen.append(f"- Mustang: {os.path.basename(os.environ['ERECHNUNG_MUSTANG_JAR'])}")
    if v.kosit_verfuegbar():
        zeilen.append(f"- KoSIT: {os.path.basename(os.path.realpath(os.environ['ERECHNUNG_KOSIT_JAR']))}, "
                      f"Konfiguration {os.environ['ERECHNUNG_KOSIT_CONFIG']}")
    zeilen += ["", "## Ergebnisse", "", "| Datei | SHA-256 | Werkzeug | Ergebnis | Details |", "|---|---|---|---|---|"]
    alle_ok = True
    for fmt, (name, inhalt) in exporte.items():
        sha = hashlib.sha256(inhalt).hexdigest()[:16]
        try:
            ergebnisse = v.pruefen(inhalt, fmt)
        except v.ValidatorNichtVerfuegbar as e:
            zeilen.append(f"| {name} | {sha}… | – | **nicht geprüft** | {e} |")
            alle_ok = False
            continue
        for erg in ergebnisse:
            bericht = f"{erg.werkzeug.lower()}_{fmt}.xml"
            with open(os.path.join(ziel, bericht), "w", encoding="utf-8") as fh:
                fh.write(erg.bericht)
            details = []
            for m in re.finditer(r'profileName="([^"]+)"[^>]*isCompliant="(\w+)"', erg.bericht):
                details.append(f"{m.group(1)}: {'konform' if m.group(2) == 'true' else 'nicht konform'}")
            for m in re.finditer(r"<profile>([^<]+)</profile>.*?<fired>(\d+)</fired>\s*<failed>(\d+)</failed>",
                                 erg.bericht, re.S):
                details.append(f"Schematron {m.group(1)}: {m.group(2)} Regeln, {m.group(3)} Fehler")
            for m in re.finditer(r'releaseDetails id="core[^"]*" version="([^"]+)"', erg.bericht):
                details.append(f"veraPDF {m.group(1)}")
            zeilen.append(f"| {name} | {sha}… | {erg.werkzeug} | {'gültig' if erg.gueltig else '**ungültig**'} "
                          f"| {'; '.join(details + erg.meldungen[:5])} ([Bericht]({bericht})) |")
            alle_ok &= erg.gueltig
    if not v.kosit_verfuegbar():
        zeilen += ["", "**Offen:** Prüfung mit dem offiziellen KoSIT-Validator und der XRechnung-Konfiguration "
                       "(siehe pruefung/kosit_einrichten.sh)."]
    with open(os.path.join(ziel, "README.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(zeilen) + "\n")
    print("\n".join(zeilen))
    return 0 if alle_ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
