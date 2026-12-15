"""Prüfung erzeugter E-Rechnungen mit externen Validatoren.

* Mustang (Mustangproject CLI, Java): PDF/A-3 über veraPDF sowie XML-Schema
  und Schematron für EN 16931, Factur-X/ZUGFeRD und XRechnung.
* KoSIT-Validator mit der offiziellen XRechnung-Konfiguration (optional,
  sobald Konfiguration und Validator vorliegen).

Wichtig: Mustang beendet sich auch bei ungültigen Dateien mit Exit-Code 0,
und der letzte Gesamtstatus im Bericht kann "valid" lauten, obwohl der
PDF/A-Teil ungültig ist. Deshalb wird jeder Teilstatus einzeln ausgewertet.

Umgebungsvariablen:
  ERECHNUNG_MUSTANG_JAR   Pfad zu Mustang-CLI-<version>.jar
  ERECHNUNG_KOSIT_JAR     Pfad zu validationtool-<version>-standalone.jar
  ERECHNUNG_KOSIT_CONFIG  Verzeichnis der entpackten XRechnung-Konfiguration
                          (enthält scenarios.xml)
  ERECHNUNG_JAVA          Java-Programm (Standard: java)
"""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from xml.etree import ElementTree as ET


@dataclass
class Pruefergebnis:
    werkzeug: str
    gueltig: bool
    meldungen: list[str] = field(default_factory=list)
    bericht: str = ""


class ValidatorNichtVerfuegbar(Exception):
    pass


def _java() -> str:
    return os.environ.get("ERECHNUNG_JAVA", "java")


def mustang_verfuegbar() -> bool:
    jar = os.environ.get("ERECHNUNG_MUSTANG_JAR", "")
    return bool(jar) and os.path.isfile(jar)


def kosit_verfuegbar() -> bool:
    jar = os.environ.get("ERECHNUNG_KOSIT_JAR", "")
    conf = os.environ.get("ERECHNUNG_KOSIT_CONFIG", "")
    return bool(jar and conf) and os.path.isfile(jar) and os.path.isfile(os.path.join(conf, "scenarios.xml"))


def mustang_bericht_auswerten(bericht: str) -> tuple[bool, list[str]]:
    """Wertet den XML-Bericht von Mustang aus (alle Teilstatus)."""
    try:
        wurzel = ET.fromstring(bericht.strip())
    except ET.ParseError:
        return False, ["Der Prüfbericht des Validators konnte nicht gelesen werden."]
    meldungen: list[str] = []
    stati = [s.get("status") for s in wurzel.iter("summary")]
    for vr in wurzel.iter("validationReport"):
        if vr.get("isCompliant") != "true":
            meldungen.append(f"PDF/A ({vr.get('profileName', '?')}): nicht konform.")
            for regel in vr.iter("rule"):
                if regel.get("status") == "failed":
                    beschreibung = (regel.findtext("description") or "").strip()
                    meldungen.append(f"  ISO 19005 {regel.get('clause')}-{regel.get('testNumber')}: "
                                     f"{beschreibung} ({regel.get('failedChecks')}×)")
    for fehler in wurzel.iter("error"):
        text = (fehler.text or "").strip()
        if text:
            meldungen.append(f"{fehler.get('type', 'Fehler')}: {text}"[:500])
    for meldung in wurzel.iter("message"):
        if meldung.get("type") in ("error", "fatal") or meldung.get("criterion"):
            meldungen.append(re.sub(r"\s+", " ", (meldung.text or "").strip())[:500])
    gueltig = bool(stati) and all(s == "valid" for s in stati) and not any(
        vr.get("isCompliant") != "true" for vr in wurzel.iter("validationReport"))
    if not gueltig and not meldungen:
        meldungen.append("Der Validator meldet ein ungültiges Dokument: " + ", ".join(str(s) for s in stati))
    return gueltig, meldungen


def mustang_pruefen(daten: bytes, endung: str, timeout: int = 180) -> Pruefergebnis:
    if not mustang_verfuegbar():
        raise ValidatorNichtVerfuegbar("Mustang-Validator ist nicht eingerichtet (ERECHNUNG_MUSTANG_JAR).")
    with tempfile.TemporaryDirectory(prefix="erechnung-pruef-") as tmp:
        quelle = os.path.join(tmp, f"pruefling.{endung}")
        with open(quelle, "wb") as fh:
            fh.write(daten)
        ergebnis = subprocess.run(
            [_java(), "-Xmx768m", "-jar", os.environ["ERECHNUNG_MUSTANG_JAR"], "--action", "validate",
             "--source", quelle, "--no-notices", "--disable-file-logging"],
            cwd=tmp, capture_output=True, timeout=timeout, text=True)
    bericht = ergebnis.stdout
    start = bericht.find("<?xml")
    bericht = bericht[start:] if start >= 0 else bericht
    gueltig, meldungen = mustang_bericht_auswerten(bericht)
    if ergebnis.returncode != 0:
        gueltig = False
        meldungen.append(f"Mustang endete mit Code {ergebnis.returncode}.")
    return Pruefergebnis("Mustang", gueltig, meldungen, bericht)


def kosit_bericht_auswerten(bericht: str) -> tuple[bool, list[str]]:
    ns = {"rep": "http://www.xoev.de/de/validator/varl/1", "svrl": "http://purl.oclc.org/dsdl/svrl"}
    try:
        wurzel = ET.fromstring(bericht)
    except ET.ParseError:
        return False, ["Der KoSIT-Prüfbericht konnte nicht gelesen werden."]
    meldungen = []
    for fa in wurzel.iterfind(".//svrl:failed-assert", ns):
        text = re.sub(r"\s+", " ", "".join(fa.itertext())).strip()
        meldungen.append(f"[{fa.get('id') or fa.get('flag', '')}] {text}"[:500])
    for m in wurzel.iterfind(".//rep:message", ns):
        if m.get("level") == "error":
            meldungen.append(f"[{m.get('code', '')}] {(m.text or '').strip()}"[:500])
    accept = wurzel.find(".//rep:assessment/rep:accept", ns)
    return accept is not None, meldungen


def kosit_pruefen(xml: bytes, timeout: int = 180) -> Pruefergebnis:
    if not kosit_verfuegbar():
        raise ValidatorNichtVerfuegbar("KoSIT-Validator/XRechnung-Konfiguration ist nicht eingerichtet.")
    conf = os.environ["ERECHNUNG_KOSIT_CONFIG"]
    with tempfile.TemporaryDirectory(prefix="erechnung-kosit-") as tmp:
        quelle = os.path.join(tmp, "pruefling.xml")
        with open(quelle, "wb") as fh:
            fh.write(xml)
        ergebnis = subprocess.run(
            [_java(), "-jar", os.environ["ERECHNUNG_KOSIT_JAR"], "-s", os.path.join(conf, "scenarios.xml"),
             "-r", conf, "-o", tmp, quelle],
            cwd=tmp, capture_output=True, timeout=timeout, text=True)
        pfad = os.path.join(tmp, "pruefling-report.xml")
        bericht = open(pfad, encoding="utf-8").read() if os.path.exists(pfad) else ""
    if not bericht:
        return Pruefergebnis("KoSIT", False, ["Kein Prüfbericht erzeugt: " + ergebnis.stderr[-500:]])
    gueltig, meldungen = kosit_bericht_auswerten(bericht)
    return Pruefergebnis("KoSIT", gueltig, meldungen, bericht)


def pruefen(daten: bytes, art: str) -> list[Pruefergebnis]:
    """art: 'xrechnung' (UBL-XML) oder 'zugferd' (Hybrid-PDF).

    Führt alle eingerichteten Prüfungen aus. Ist kein Validator verfügbar,
    wird ValidatorNichtVerfuegbar geworfen.
    """
    ergebnisse = []
    if art == "xrechnung":
        if kosit_verfuegbar():
            ergebnisse.append(kosit_pruefen(daten))
        if mustang_verfuegbar():
            ergebnisse.append(mustang_pruefen(daten, "xml"))
    elif art == "zugferd":
        if mustang_verfuegbar():
            ergebnisse.append(mustang_pruefen(daten, "pdf"))
    else:
        raise ValueError(art)
    if not ergebnisse:
        raise ValidatorNichtVerfuegbar(f"Für {art} ist kein Validator eingerichtet.")
    return ergebnisse
