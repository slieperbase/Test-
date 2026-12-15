#!/usr/bin/env python3
"""PDF zu E-Rechnung: Kern und CLI-Assistent.

Erzeugt aus eigenen, bereits erstellten PDF-Rechnungen
  * XRechnung 3.0 (UBL 2.1 Invoice) und
  * ZUGFeRD 2 / Factur-X (Profil EN 16931) als Hybrid-PDF.

Grundsatz: Das PDF ist keine strukturierte Datenquelle. Aus dem Text werden
nur eindeutig erkannte Werte als *Vorschläge* übernommen; alle Werte prüft und
ergänzt der Aussteller. Nichts wird geraten oder als Platzhalter ausgegeben.

Unterstützter Umfang (bewusst eng, erst nach passenden Tests erweitern):
deutsche Standardrechnung (Typ 380) in EUR, Umsatzsteuer 7 % und/oder 19 %
(Kategorie S), SEPA-Überweisung (Code 58). Keine Gutschriften, Skonti,
Rabatte, Zuschläge, Abschläge oder Sondersteuern.
"""

from __future__ import annotations

import argparse
import copy
import datetime as _dt
import hashlib
import io
import json
import os
import re
import sys
import zipfile
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from xml.sax.saxutils import escape as _xml_escape

__version__ = "0.1.0"

MAX_PDF_BYTES = 10 * 1024 * 1024
ZWEI = Decimal("0.01")
ERLAUBTE_STEUERSAETZE = (Decimal("7"), Decimal("19"))
WAEHRUNG = "EUR"

XRECHNUNG_CUSTOMIZATION = "urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0"
XRECHNUNG_PROFILE = "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0"
FACTURX_GUIDELINE = "urn:cen.eu:en16931:2017"

# Auswahl aus UN/ECE Recommendation 20 (+ Rec. 21), wie in XRechnung zulässig.
EINHEITEN = {
    "H87": "Stück",
    "C62": "Einheit",
    "HUR": "Stunde",
    "DAY": "Tag",
    "MON": "Monat",
    "KGM": "Kilogramm",
    "MTR": "Meter",
    "LTR": "Liter",
    "MTK": "Quadratmeter",
    "LS": "Pauschale",
}

# Schemata für elektronische Adressen (CEF EAS), auf das Übliche beschränkt.
ADRESS_SCHEMATA = {
    "EM": "E-Mail-Adresse",
    "0204": "Leitweg-ID",
    "9930": "USt-IdNr. (DE)",
    "0088": "GLN",
}

FORMATE = ("xrechnung", "zugferd", "zip")


class ERechnungFehler(Exception):
    """Fachlicher Fehler mit einer Liste verständlicher Meldungen."""

    def __init__(self, meldungen):
        if isinstance(meldungen, str):
            meldungen = [meldungen]
        self.meldungen = list(meldungen)
        super().__init__("; ".join(self.meldungen))


# ---------------------------------------------------------------------------
# Hilfsfunktionen
# ---------------------------------------------------------------------------

def sha256_hex(daten: bytes) -> str:
    return hashlib.sha256(daten).hexdigest()


def runden(wert: Decimal) -> Decimal:
    return wert.quantize(ZWEI, rounding=ROUND_HALF_UP)


def betrag_text(wert: Decimal) -> str:
    return format(runden(wert), "f")


def satz_text(wert: Decimal) -> str:
    """Steuersatz ohne überflüssige Nachkommastellen, z. B. '19' oder '7'."""
    t = format(wert.normalize(), "f")
    return t


def de_betrag(wert: Decimal) -> str:
    """1234.5 -> '1.234,50' (deutsche Schreibweise)."""
    s = f"{runden(wert):,.2f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def zahl(wert, feld: str, fehler: list, *, max_nachkomma=2, positiv=True, pflicht=True):
    """Liest eine Dezimalzahl (Punkt oder deutsches Komma) streng ein."""
    if wert is None or (isinstance(wert, str) and not wert.strip()):
        if pflicht:
            fehler.append(f"{feld}: Angabe fehlt.")
        return None
    if isinstance(wert, float):
        fehler.append(f"{feld}: bitte als Text oder Ganzzahl übergeben, nicht als Gleitkommazahl.")
        return None
    text = str(wert).strip().replace(" ", "").replace(" ", "")
    if re.fullmatch(r"-?\d{1,3}(\.\d{3})+,\d+", text) or re.fullmatch(r"-?\d{1,3}(\.\d{3}){2,}", text):
        text = text.replace(".", "").replace(",", ".")  # 1.234,56 bzw. 1.234.567
    elif re.fullmatch(r"-?[1-9]\d{0,2}\.\d{3}", text):
        fehler.append(f"{feld}: '{wert}' ist mehrdeutig (Tausenderpunkt oder Dezimalpunkt?). "
                      "Bitte z. B. 1250 oder 1,250 schreiben.")
        return None
    elif "," in text:
        text = text.replace(",", ".")
    if not re.fullmatch(r"-?\d+(\.\d+)?", text):
        fehler.append(f"{feld}: '{wert}' ist keine gültige Zahl.")
        return None
    try:
        d = Decimal(text)
    except InvalidOperation:
        fehler.append(f"{feld}: '{wert}' ist keine gültige Zahl.")
        return None
    if -d.as_tuple().exponent > max_nachkomma:
        fehler.append(f"{feld}: höchstens {max_nachkomma} Nachkommastellen erlaubt.")
        return None
    if positiv and d <= 0:
        fehler.append(f"{feld}: muss größer als 0 sein.")
        return None
    return d


def datum(wert, feld: str, fehler: list, *, pflicht=True):
    if not wert or not str(wert).strip():
        if pflicht:
            fehler.append(f"{feld}: Angabe fehlt.")
        return None
    text = str(wert).strip()
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", text)
    try:
        if m:
            return _dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        return _dt.date.fromisoformat(text)
    except ValueError:
        fehler.append(f"{feld}: '{text}' ist kein gültiges Datum (TT.MM.JJJJ oder JJJJ-MM-TT).")
        return None


def iban_gueltig(iban: str) -> bool:
    iban = re.sub(r"\s+", "", iban or "").upper()
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", iban):
        return False
    if iban.startswith("DE") and len(iban) != 22:
        return False
    umgestellt = iban[4:] + iban[:4]
    ziffern = "".join(str(int(c, 36)) for c in umgestellt)
    return int(ziffern) % 97 == 1


def ust_id_gueltig(ust_id: str) -> bool:
    ust_id = re.sub(r"\s+", "", ust_id or "").upper()
    if ust_id.startswith("DE"):
        return bool(re.fullmatch(r"DE\d{9}", ust_id))
    return bool(re.fullmatch(r"[A-Z]{2}[A-Z0-9+*]{2,13}", ust_id))


def email_gueltig(adresse: str) -> bool:
    return bool(re.fullmatch(r"[^@\s<>\"']+@[^@\s<>\"']+\.[A-Za-z]{2,}", adresse or ""))


def x(text) -> str:
    """XML-Escaping für Text und Attributwerte."""
    return _xml_escape(str(text), {'"': "&quot;"})


def _text(d: dict, *pfad) -> str:
    for p in pfad:
        d = d.get(p) if isinstance(d, dict) else None
    return str(d).strip() if d is not None else ""


# ---------------------------------------------------------------------------
# Datenmodell
# ---------------------------------------------------------------------------

def leere_rechnung() -> dict:
    """JSON-Datenmodell einer Rechnung (alle Werte als Text)."""
    partei = {"name": "", "strasse": "", "plz": "", "ort": "", "land": "DE",
              "elektronische_adresse": "", "elektronische_adresse_schema": "EM"}
    verkaeufer = dict(partei, ust_id="", steuernummer="",
                      kontakt={"name": "", "telefon": "", "email": ""})
    return {
        "rechnungsnummer": "",
        "rechnungsdatum": "",
        "faelligkeitsdatum": "",
        "leistungsdatum": "",
        "waehrung": WAEHRUNG,
        "kaeuferreferenz": "",
        "verkaeufer": verkaeufer,
        "kaeufer": dict(partei),
        "zahlung": {"iban": "", "bic": "", "kontoinhaber": "", "verwendungszweck": ""},
        "positionen": [],
        "summen_pdf": {"netto": "", "ust": "", "brutto": ""},
    }


def neue_position() -> dict:
    return {"bezeichnung": "", "menge": "", "einheit": "H87", "einzelpreis": "", "ust_satz": "19"}


def pruefe_und_berechne(daten: dict, fuer_format: str = "beide") -> dict:
    """Prüft die Eingaben, berechnet Summen mit Decimal und vergleicht sie mit
    den aus dem PDF übernommenen Summen.

    fuer_format: 'xrechnung', 'zugferd' oder 'beide' (bzw. 'zip').
    Liefert ein normalisiertes Rechnungsobjekt oder wirft ERechnungFehler.
    """
    if not isinstance(daten, dict):
        raise ERechnungFehler("Die Rechnungsdaten müssen ein JSON-Objekt sein.")
    xr = fuer_format in ("xrechnung", "beide", "zip")
    f: list[str] = []

    def t(*pfad):
        return _text(daten, *pfad)

    r: dict = {"waehrung": WAEHRUNG}
    if t("waehrung") and t("waehrung") != WAEHRUNG:
        f.append("Währung: Unterstützt wird derzeit nur EUR.")

    r["rechnungsnummer"] = t("rechnungsnummer")
    if not r["rechnungsnummer"]:
        f.append("Rechnungsnummer: Angabe fehlt.")
    elif len(r["rechnungsnummer"]) > 50 or re.search(r"[\x00-\x1f]", r["rechnungsnummer"]):
        f.append("Rechnungsnummer: zu lang oder enthält Steuerzeichen.")
    r["rechnungsdatum"] = datum(t("rechnungsdatum"), "Rechnungsdatum", f)
    r["faelligkeitsdatum"] = datum(t("faelligkeitsdatum"), "Fälligkeitsdatum", f)
    r["leistungsdatum"] = datum(t("leistungsdatum"), "Leistungsdatum", f, pflicht=False)
    if r["rechnungsdatum"] and r["faelligkeitsdatum"] and r["faelligkeitsdatum"] < r["rechnungsdatum"]:
        f.append("Fälligkeitsdatum: liegt vor dem Rechnungsdatum.")

    r["kaeuferreferenz"] = t("kaeuferreferenz")
    if xr and not r["kaeuferreferenz"]:
        f.append("Käuferreferenz (bei Behörden die Leitweg-ID): für XRechnung Pflicht. "
                 "Bitte nur den vom Empfänger genannten Wert eintragen.")

    def partei(rolle: str, titel: str, verkaeufer: bool):
        p = {k: t(rolle, k) for k in ("name", "strasse", "plz", "ort", "land",
                                       "elektronische_adresse", "elektronische_adresse_schema")}
        p["land"] = (p["land"] or "DE").upper()
        for k, n in (("name", "Name"), ("strasse", "Straße und Hausnummer"),
                     ("plz", "PLZ"), ("ort", "Ort")):
            if not p[k]:
                f.append(f"{titel}: {n} fehlt.")
        if not re.fullmatch(r"[A-Z]{2}", p["land"]):
            f.append(f"{titel}: Ländercode muss aus zwei Buchstaben bestehen (z. B. DE).")
        elif p["land"] == "DE" and p["plz"] and not re.fullmatch(r"\d{5}", p["plz"]):
            f.append(f"{titel}: deutsche PLZ muss fünfstellig sein.")
        schema = p["elektronische_adresse_schema"] or "EM"
        p["elektronische_adresse_schema"] = schema
        if schema not in ADRESS_SCHEMATA:
            f.append(f"{titel}: Schema der elektronischen Adresse '{schema}' wird nicht unterstützt.")
        if p["elektronische_adresse"]:
            if schema == "EM" and not email_gueltig(p["elektronische_adresse"]):
                f.append(f"{titel}: elektronische Adresse ist keine gültige E-Mail-Adresse.")
        elif xr:
            f.append(f"{titel}: elektronische Adresse fehlt (für XRechnung Pflicht).")
        if verkaeufer:
            p["ust_id"] = re.sub(r"\s+", "", t(rolle, "ust_id")).upper()
            p["steuernummer"] = t(rolle, "steuernummer")
            if not p["ust_id"] and not p["steuernummer"]:
                f.append("Verkäufer: USt-IdNr. oder Steuernummer fehlt.")
            if p["ust_id"] and not ust_id_gueltig(p["ust_id"]):
                f.append("Verkäufer: USt-IdNr. hat kein gültiges Format (DE + 9 Ziffern).")
            if p["steuernummer"] and not re.fullmatch(r"[0-9/ ]{10,16}", p["steuernummer"]):
                f.append("Verkäufer: Steuernummer hat kein plausibles Format.")
            k = {n: t(rolle, "kontakt", n) for n in ("name", "telefon", "email")}
            if xr:
                for n, titel_k in (("name", "Name"), ("telefon", "Telefon"), ("email", "E-Mail")):
                    if not k[n]:
                        f.append(f"Verkäuferkontakt: {titel_k} fehlt (für XRechnung Pflicht).")
            if k["email"] and not email_gueltig(k["email"]):
                f.append("Verkäuferkontakt: E-Mail-Adresse ist ungültig.")
            if k["telefon"] and not re.fullmatch(r"[0-9+()/ \-]{3,}", k["telefon"]):
                f.append("Verkäuferkontakt: Telefonnummer enthält ungültige Zeichen.")
            p["kontakt"] = k
        return p

    r["verkaeufer"] = partei("verkaeufer", "Verkäufer", True)
    r["kaeufer"] = partei("kaeufer", "Käufer", False)

    z = {k: t("zahlung", k) for k in ("iban", "bic", "kontoinhaber", "verwendungszweck")}
    z["iban"] = re.sub(r"\s+", "", z["iban"]).upper()
    z["bic"] = re.sub(r"\s+", "", z["bic"]).upper()
    if not z["iban"]:
        f.append("Zahlung: IBAN fehlt.")
    elif not iban_gueltig(z["iban"]):
        f.append("Zahlung: IBAN ist ungültig (Prüfziffer oder Länge).")
    if z["bic"] and not re.fullmatch(r"[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?", z["bic"]):
        f.append("Zahlung: BIC hat kein gültiges Format.")
    r["zahlung"] = z

    positionen = daten.get("positionen")
    if not isinstance(positionen, list) or not positionen:
        f.append("Positionen: mindestens eine Position ist nötig.")
        positionen = []
    if len(positionen) > 500:
        f.append("Positionen: höchstens 500 Positionen werden unterstützt.")
        positionen = []
    r["positionen"] = []
    for i, pos in enumerate(positionen, start=1):
        if not isinstance(pos, dict):
            f.append(f"Position {i}: ungültiges Format.")
            continue
        titel = f"Position {i}"
        bez = _text(pos, "bezeichnung")
        if not bez:
            f.append(f"{titel}: Bezeichnung fehlt.")
        menge = zahl(pos.get("menge"), f"{titel}: Menge", f, max_nachkomma=4)
        preis = zahl(pos.get("einzelpreis"), f"{titel}: Einzelpreis (netto)", f, max_nachkomma=4)
        einheit = _text(pos, "einheit") or "H87"
        if einheit not in EINHEITEN:
            f.append(f"{titel}: Einheit '{einheit}' wird nicht unterstützt.")
        satz = zahl(pos.get("ust_satz"), f"{titel}: USt-Satz", f, max_nachkomma=2)
        if satz is not None and satz not in ERLAUBTE_STEUERSAETZE:
            f.append(f"{titel}: USt-Satz {satz} % wird nicht unterstützt (nur 7 % oder 19 %).")
            satz = None
        netto = runden(menge * preis) if (menge is not None and preis is not None) else None
        r["positionen"].append({"nr": i, "bezeichnung": bez, "menge": menge, "einheit": einheit,
                                "einzelpreis": preis, "ust_satz": satz, "netto": netto})

    pdf_summen = {}
    for k, n in (("netto", "Nettosumme"), ("ust", "Umsatzsteuer"), ("brutto", "Bruttosumme")):
        pdf_summen[k] = zahl(_text(daten, "summen_pdf", k), f"PDF-Summe {n}", f,
                             max_nachkomma=2, positiv=(k != "ust"))
        if k == "ust" and pdf_summen[k] is not None and pdf_summen[k] < 0:
            f.append("PDF-Summe Umsatzsteuer: darf nicht negativ sein.")

    if f:
        raise ERechnungFehler(f)

    # Summen je Steuersatz (Steuer je Satz aus der Bemessungsgrundlage gerundet).
    gruppen: dict[Decimal, Decimal] = {}
    for p in r["positionen"]:
        gruppen[p["ust_satz"]] = gruppen.get(p["ust_satz"], Decimal("0")) + p["netto"]
    steuer = []
    for s in sorted(gruppen):
        basis = runden(gruppen[s])
        steuer.append({"satz": s, "basis": basis, "steuer": runden(basis * s / 100)})
    netto = runden(sum((p["netto"] for p in r["positionen"]), Decimal("0")))
    ust = runden(sum((g["steuer"] for g in steuer), Decimal("0")))
    brutto = netto + ust
    r["steuer"] = steuer
    r["summen"] = {"netto": netto, "ust": ust, "brutto": brutto}
    r["summen_pdf"] = pdf_summen

    abw = []
    for k, n in (("netto", "Nettosumme"), ("ust", "Umsatzsteuer"), ("brutto", "Bruttosumme")):
        if r["summen"][k] != pdf_summen[k]:
            abw.append(f"{n}: berechnet {de_betrag(r['summen'][k])} €, im PDF {de_betrag(pdf_summen[k])} €.")
    if abw:
        raise ERechnungFehler(["Die aus den Positionen berechneten Summen weichen vom PDF ab. "
                               "Bitte Positionen, Mengen, Preise und Steuersätze prüfen."] + abw)
    return r


def summen_als_text(r: dict) -> dict:
    """Berechnete Werte JSON-tauglich für die Oberfläche."""
    return {
        "netto": betrag_text(r["summen"]["netto"]),
        "ust": betrag_text(r["summen"]["ust"]),
        "brutto": betrag_text(r["summen"]["brutto"]),
        "steuer": [{"satz": satz_text(g["satz"]), "basis": betrag_text(g["basis"]),
                    "steuer": betrag_text(g["steuer"])} for g in r["steuer"]],
        "positionen": [{"nr": p["nr"], "netto": betrag_text(p["netto"])} for p in r["positionen"]],
    }


# ---------------------------------------------------------------------------
# PDF lesen und Vorschläge erzeugen
# ---------------------------------------------------------------------------

def pdf_pruefen_grundlegend(pdf: bytes) -> None:
    if not pdf:
        raise ERechnungFehler("Die Datei ist leer.")
    if len(pdf) > MAX_PDF_BYTES:
        raise ERechnungFehler("Die PDF-Datei ist größer als 10 MiB.")
    if not pdf[:1024].lstrip().startswith(b"%PDF-"):
        raise ERechnungFehler("Die Datei ist keine PDF-Datei.")


def _pdf_reader(pdf: bytes):
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    pdf_pruefen_grundlegend(pdf)
    try:
        reader = PdfReader(io.BytesIO(pdf), strict=False)
        if reader.is_encrypted:
            raise ERechnungFehler("Die PDF-Datei ist verschlüsselt oder kennwortgeschützt. "
                                  "Bitte eine unverschlüsselte Fassung verwenden.")
        _ = len(reader.pages)
    except ERechnungFehler:
        raise
    except (PdfReadError, Exception) as e:  # pypdf wirft unterschiedliche Fehler
        raise ERechnungFehler(f"Die PDF-Datei konnte nicht gelesen werden ({type(e).__name__}).")
    return reader


def text_extrahieren(pdf: bytes) -> tuple[str, int]:
    reader = _pdf_reader(pdf)
    seiten = []
    for seite in reader.pages[:50]:
        try:
            seiten.append(seite.extract_text() or "")
        except Exception:
            seiten.append("")
    return "\n\f\n".join(seiten), len(reader.pages)


def hat_textschicht(text: str) -> bool:
    return len(re.sub(r"\s+", "", text or "")) >= 20


def pdf_eigenschaften(pdf: bytes) -> dict:
    """Prüft, was eine PDF/A-3-Einbettung sicher verhindert (z. B. nicht
    eingebettete Schriften). Ersetzt keine vollständige PDF/A-Prüfung."""
    from pypdf.generic import IndirectObject

    reader = _pdf_reader(pdf)
    nicht_eingebettet = set()
    gesehen = set()

    def aufloesen(o):
        return o.get_object() if isinstance(o, IndirectObject) else o

    def fonts_pruefen(res):
        res = aufloesen(res)
        if not res or "/Font" not in res:
            pass
        else:
            for _n, fobj in aufloesen(res["/Font"]).items():
                font = aufloesen(fobj)
                key = id(font)
                if key in gesehen:
                    continue
                gesehen.add(key)
                subtype = font.get("/Subtype")
                if subtype == "/Type3":
                    continue
                if subtype == "/Type0":
                    desc = aufloesen(aufloesen(font["/DescendantFonts"])[0]).get("/FontDescriptor")
                else:
                    desc = font.get("/FontDescriptor")
                desc = aufloesen(desc)
                if not desc or not any(k in desc for k in ("/FontFile", "/FontFile2", "/FontFile3")):
                    nicht_eingebettet.add(str(font.get("/BaseFont", "unbekannt")).lstrip("/"))
        if res and "/XObject" in res:
            for _n, xo in aufloesen(res["/XObject"]).items():
                xo = aufloesen(xo)
                if xo.get("/Subtype") == "/Form" and "/Resources" in xo and id(xo) not in gesehen:
                    gesehen.add(id(xo))
                    fonts_pruefen(xo["/Resources"])

    for seite in reader.pages:
        if "/Resources" in seite:
            fonts_pruefen(seite["/Resources"])
    return {"seiten": len(reader.pages), "nicht_eingebettete_schriften": sorted(nicht_eingebettet)}


_BETRAG = r"(-?\d{1,3}(?:\.\d{3})*,\d{2}|-?\d+,\d{2})"
_DATUM = r"(\d{1,2}\.\d{1,2}\.\d{4})"


def _de_zu_decimal(s: str) -> Decimal:
    return Decimal(s.replace(".", "").replace(",", "."))


def _eindeutig(treffer) -> str | None:
    werte = {w.strip() for w in treffer if w and w.strip()}
    return werte.pop() if len(werte) == 1 else None


def vorschlaege(text: str) -> dict:
    """Regelbasierte Vorschläge für Kopffelder und Summen.

    Nur Werte, die genau einmal (bzw. immer gleich) erkannt werden, werden
    vorgeschlagen. Rückgabe: {'felder': {pfad: wert}, 'hinweise': [...]}.
    """
    felder: dict[str, str] = {}
    hinweise: list[str] = []
    t = text.replace(" ", " ")

    def suche(muster, pfad, umwandeln=None, flags=re.IGNORECASE):
        wert = _eindeutig(re.findall(muster, t, flags))
        if wert is not None:
            felder[pfad] = umwandeln(wert) if umwandeln else wert
        return wert

    suche(r"Rechnungs(?:-\s*|\s*)(?:nummer|nr\.?)\s*[:#]?\s*([A-Z0-9][A-Z0-9\-/._]{1,40})",
          "rechnungsnummer")

    def iso(d):
        tg, mo, ja = d.split(".")
        try:
            return _dt.date(int(ja), int(mo), int(tg)).isoformat()
        except ValueError:
            return ""

    suche(r"Rechnungsdatum\s*:?\s*" + _DATUM, "rechnungsdatum", iso)
    suche(r"(?:Fällig(?:keit|keitsdatum)?(?:\s+am)?|Zahlbar\s+bis(?:\s+zum)?|Zahlungsziel)\s*:?\s*" + _DATUM,
          "faelligkeitsdatum", iso)
    suche(r"(?:Leistungsdatum|Lieferdatum|Leistungszeitraum\s+bis)\s*:?\s*" + _DATUM, "leistungsdatum", iso)
    for k in [k for k, v in felder.items() if v == ""]:
        del felder[k]

    ibans = {re.sub(r"\s+", "", m).upper()
             for m in re.findall(r"\b([A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){3,7}(?:\s?[A-Z0-9]{1,3})?)\b", t)}
    ibans = {i for i in ibans if iban_gueltig(i)}
    if len(ibans) == 1:
        felder["zahlung.iban"] = ibans.pop()
    elif len(ibans) > 1:
        hinweise.append("Mehrere IBAN gefunden – bitte die richtige selbst eintragen.")
    suche(r"\bBIC\s*:?\s*([A-Z]{6}[A-Z0-9]{2}(?:[A-Z0-9]{3})?)\b", "zahlung.bic", flags=0)

    ust_ids = set(re.findall(r"\b(DE\s?\d{3}\s?\d{3}\s?\d{3})\b", t))
    ust_ids = {re.sub(r"\s", "", u) for u in ust_ids}
    if len(ust_ids) == 1:
        felder["verkaeufer.ust_id"] = ust_ids.pop()
    elif len(ust_ids) > 1:
        hinweise.append("Mehrere USt-IdNr. gefunden (Verkäufer und Käufer?) – bitte zuordnen.")
    suche(r"(?:Steuernummer|St\.?-?Nr\.?)\s*:?\s*(\d{2,3}/\d{3,4}/\d{4,5}|\d{10,13})", "verkaeufer.steuernummer")

    netto = suche(r"(?:Nettobetrag|Summe\s+netto|Netto(?:summe)?|Zwischensumme)\s*:?\s*(?:EUR|€)?\s*" + _BETRAG,
                  "summen_pdf.netto", lambda v: format(_de_zu_decimal(v), "f"))
    brutto = suche(r"(?:Gesamtbetrag|Rechnungsbetrag|Bruttobetrag|Summe\s+brutto|Zu\s+zahlen(?:der\s+Betrag)?)"
                   r"\s*:?\s*(?:EUR|€)?\s*" + _BETRAG,
                   "summen_pdf.brutto", lambda v: format(_de_zu_decimal(v), "f"))
    ust_betraege = re.findall(r"(?:USt\.?|MwSt\.?|Umsatzsteuer|Mehrwertsteuer)[^\n]{0,30}?"
                              r"(?:EUR|€)?\s*" + _BETRAG + r"\s*(?:EUR|€)?\s*$", t, re.IGNORECASE | re.MULTILINE)
    if ust_betraege:
        summe = sum((_de_zu_decimal(b) for b in ust_betraege), Decimal("0"))
        if netto and brutto and _de_zu_decimal(netto) + summe == _de_zu_decimal(brutto):
            felder["summen_pdf.ust"] = format(summe, "f")
        elif len(set(ust_betraege)) == 1 and len(ust_betraege) == 1:
            felder["summen_pdf.ust"] = format(summe, "f")
        else:
            hinweise.append("Umsatzsteuerbeträge nicht eindeutig erkannt – bitte Summe eintragen.")

    if not hat_textschicht(text):
        hinweise.insert(0, "Das PDF enthält keine (ausreichende) Textschicht, vermutlich ein Scan. "
                           "Bitte alle Angaben manuell eintragen. OCR wird derzeit nicht angeboten.")
    hinweise.append("Positionen, Parteien und Kontaktdaten werden nicht automatisch erkannt – "
                    "bitte vollständig prüfen bzw. eintragen.")
    return {"felder": felder, "hinweise": hinweise}


def vorschlaege_anwenden(daten: dict, felder: dict) -> dict:
    daten = copy.deepcopy(daten)
    for pfad, wert in felder.items():
        ziel = daten
        teile = pfad.split(".")
        for teil in teile[:-1]:
            ziel = ziel.setdefault(teil, {})
        ziel[teile[-1]] = wert
    return daten


def pdf_lesen(pdf: bytes) -> dict:
    text, seiten = text_extrahieren(pdf)
    v = vorschlaege(text)
    return {
        "sha256": sha256_hex(pdf),
        "seiten": seiten,
        "textschicht": hat_textschicht(text),
        "text": text[:200_000],
        "vorschlaege": v["felder"],
        "hinweise": v["hinweise"],
        "daten": vorschlaege_anwenden(leere_rechnung(), v["felder"]),
    }


def sichtteil_abgleichen(r: dict, pdf_text: str, bestaetigt: bool) -> None:
    """Grober Abgleich zwischen sichtbarem PDF und XML-Daten.

    Bei vorhandener Textschicht müssen Rechnungsnummer und Bruttobetrag im
    PDF-Text vorkommen. Ohne Textschicht ist eine ausdrückliche Bestätigung
    des manuellen Abgleichs nötig.
    """
    if not hat_textschicht(pdf_text):
        if not bestaetigt:
            raise ERechnungFehler("Das PDF hat keine Textschicht. Bitte bestätigen, dass Sie die Eingaben "
                                  "mit dem sichtbaren Dokument abgeglichen haben.")
        return
    kompakt = re.sub(r"\s+", "", pdf_text)
    fehler = []
    if re.sub(r"\s+", "", r["rechnungsnummer"]) not in kompakt:
        fehler.append(f"Die Rechnungsnummer '{r['rechnungsnummer']}' kommt im PDF-Text nicht vor.")
    if de_betrag(r["summen"]["brutto"]) not in kompakt:
        fehler.append(f"Der Bruttobetrag {de_betrag(r['summen']['brutto'])} kommt im PDF-Text nicht vor.")
    if fehler:
        raise ERechnungFehler(["Sichtteil und Eingaben passen nicht zusammen."] + fehler)


# ---------------------------------------------------------------------------
# XML-Erzeugung
# ---------------------------------------------------------------------------

def _ubl_partei(p: dict, verkaeufer: bool) -> str:
    teile = [f'<cbc:EndpointID schemeID="{x(p["elektronische_adresse_schema"])}">'
             f'{x(p["elektronische_adresse"])}</cbc:EndpointID>' if p["elektronische_adresse"] else "",
             "<cac:PostalAddress>",
             f"<cbc:StreetName>{x(p['strasse'])}</cbc:StreetName>",
             f"<cbc:CityName>{x(p['ort'])}</cbc:CityName>",
             f"<cbc:PostalZone>{x(p['plz'])}</cbc:PostalZone>",
             f"<cac:Country><cbc:IdentificationCode>{x(p['land'])}</cbc:IdentificationCode></cac:Country>",
             "</cac:PostalAddress>"]
    if verkaeufer:
        if p["ust_id"]:
            teile.append(f"<cac:PartyTaxScheme><cbc:CompanyID>{x(p['ust_id'])}</cbc:CompanyID>"
                         "<cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:PartyTaxScheme>")
        if p["steuernummer"]:
            teile.append(f"<cac:PartyTaxScheme><cbc:CompanyID>{x(p['steuernummer'])}</cbc:CompanyID>"
                         "<cac:TaxScheme><cbc:ID>FC</cbc:ID></cac:TaxScheme></cac:PartyTaxScheme>")
    teile.append(f"<cac:PartyLegalEntity><cbc:RegistrationName>{x(p['name'])}</cbc:RegistrationName>"
                 "</cac:PartyLegalEntity>")
    if verkaeufer and any(p["kontakt"].values()):
        k = p["kontakt"]
        teile.append("<cac:Contact>"
                     + (f"<cbc:Name>{x(k['name'])}</cbc:Name>" if k["name"] else "")
                     + (f"<cbc:Telephone>{x(k['telefon'])}</cbc:Telephone>" if k["telefon"] else "")
                     + (f"<cbc:ElectronicMail>{x(k['email'])}</cbc:ElectronicMail>" if k["email"] else "")
                     + "</cac:Contact>")
    return "<cac:Party>" + "".join(teile) + "</cac:Party>"


def ubl_xml(r: dict) -> bytes:
    """XRechnung 3.0 im UBL-2.1-Invoice-Format."""
    cur = f'currencyID="{WAEHRUNG}"'
    z = r["zahlung"]
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<ubl:Invoice xmlns:ubl="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2" '
           'xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2" '
           'xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">',
           f"<cbc:CustomizationID>{XRECHNUNG_CUSTOMIZATION}</cbc:CustomizationID>",
           f"<cbc:ProfileID>{XRECHNUNG_PROFILE}</cbc:ProfileID>",
           f"<cbc:ID>{x(r['rechnungsnummer'])}</cbc:ID>",
           f"<cbc:IssueDate>{r['rechnungsdatum'].isoformat()}</cbc:IssueDate>",
           f"<cbc:DueDate>{r['faelligkeitsdatum'].isoformat()}</cbc:DueDate>",
           "<cbc:InvoiceTypeCode>380</cbc:InvoiceTypeCode>",
           f"<cbc:DocumentCurrencyCode>{WAEHRUNG}</cbc:DocumentCurrencyCode>"]
    if r["kaeuferreferenz"]:
        out.append(f"<cbc:BuyerReference>{x(r['kaeuferreferenz'])}</cbc:BuyerReference>")
    out.append("<cac:AccountingSupplierParty>" + _ubl_partei(r["verkaeufer"], True)
               + "</cac:AccountingSupplierParty>")
    out.append("<cac:AccountingCustomerParty>" + _ubl_partei(r["kaeufer"], False)
               + "</cac:AccountingCustomerParty>")
    if r["leistungsdatum"]:
        out.append(f"<cac:Delivery><cbc:ActualDeliveryDate>{r['leistungsdatum'].isoformat()}"
                   "</cbc:ActualDeliveryDate></cac:Delivery>")
    out.append("<cac:PaymentMeans><cbc:PaymentMeansCode>58</cbc:PaymentMeansCode>"
               + (f"<cbc:PaymentID>{x(z['verwendungszweck'])}</cbc:PaymentID>" if z["verwendungszweck"] else "")
               + f"<cac:PayeeFinancialAccount><cbc:ID>{x(z['iban'])}</cbc:ID>"
               + (f"<cbc:Name>{x(z['kontoinhaber'])}</cbc:Name>" if z["kontoinhaber"] else "")
               + (f"<cac:FinancialInstitutionBranch><cbc:ID>{x(z['bic'])}</cbc:ID></cac:FinancialInstitutionBranch>"
                  if z["bic"] else "")
               + "</cac:PayeeFinancialAccount></cac:PaymentMeans>")
    out.append(f"<cac:TaxTotal><cbc:TaxAmount {cur}>{betrag_text(r['summen']['ust'])}</cbc:TaxAmount>")
    for g in r["steuer"]:
        out.append(f"<cac:TaxSubtotal><cbc:TaxableAmount {cur}>{betrag_text(g['basis'])}</cbc:TaxableAmount>"
                   f"<cbc:TaxAmount {cur}>{betrag_text(g['steuer'])}</cbc:TaxAmount>"
                   f"<cac:TaxCategory><cbc:ID>S</cbc:ID><cbc:Percent>{satz_text(g['satz'])}</cbc:Percent>"
                   "<cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:TaxCategory></cac:TaxSubtotal>")
    out.append("</cac:TaxTotal>")
    s = r["summen"]
    out.append(f"<cac:LegalMonetaryTotal>"
               f"<cbc:LineExtensionAmount {cur}>{betrag_text(s['netto'])}</cbc:LineExtensionAmount>"
               f"<cbc:TaxExclusiveAmount {cur}>{betrag_text(s['netto'])}</cbc:TaxExclusiveAmount>"
               f"<cbc:TaxInclusiveAmount {cur}>{betrag_text(s['brutto'])}</cbc:TaxInclusiveAmount>"
               f"<cbc:PayableAmount {cur}>{betrag_text(s['brutto'])}</cbc:PayableAmount>"
               "</cac:LegalMonetaryTotal>")
    for p in r["positionen"]:
        out.append(f"<cac:InvoiceLine><cbc:ID>{p['nr']}</cbc:ID>"
                   f'<cbc:InvoicedQuantity unitCode="{x(p["einheit"])}">{format(p["menge"], "f")}</cbc:InvoicedQuantity>'
                   f"<cbc:LineExtensionAmount {cur}>{betrag_text(p['netto'])}</cbc:LineExtensionAmount>"
                   f"<cac:Item><cbc:Name>{x(p['bezeichnung'])}</cbc:Name>"
                   f"<cac:ClassifiedTaxCategory><cbc:ID>S</cbc:ID><cbc:Percent>{satz_text(p['ust_satz'])}</cbc:Percent>"
                   "<cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:ClassifiedTaxCategory></cac:Item>"
                   f"<cac:Price><cbc:PriceAmount {cur}>{format(p['einzelpreis'], 'f')}</cbc:PriceAmount></cac:Price>"
                   "</cac:InvoiceLine>")
    out.append("</ubl:Invoice>")
    return "\n".join(out).encode("utf-8")


def _cii_datum(d: _dt.date) -> str:
    return f'<udt:DateTimeString format="102">{d.strftime("%Y%m%d")}</udt:DateTimeString>'


def _cii_partei(tag: str, p: dict, verkaeufer: bool) -> str:
    teile = [f"<ram:{tag}>", f"<ram:Name>{x(p['name'])}</ram:Name>"]
    if verkaeufer and any(p["kontakt"].values()):
        k = p["kontakt"]
        teile.append("<ram:DefinedTradeContact>"
                     + (f"<ram:PersonName>{x(k['name'])}</ram:PersonName>" if k["name"] else "")
                     + (f"<ram:TelephoneUniversalCommunication><ram:CompleteNumber>{x(k['telefon'])}"
                        "</ram:CompleteNumber></ram:TelephoneUniversalCommunication>" if k["telefon"] else "")
                     + (f"<ram:EmailURIUniversalCommunication><ram:URIID>{x(k['email'])}</ram:URIID>"
                        "</ram:EmailURIUniversalCommunication>" if k["email"] else "")
                     + "</ram:DefinedTradeContact>")
    teile.append(f"<ram:PostalTradeAddress><ram:PostcodeCode>{x(p['plz'])}</ram:PostcodeCode>"
                 f"<ram:LineOne>{x(p['strasse'])}</ram:LineOne><ram:CityName>{x(p['ort'])}</ram:CityName>"
                 f"<ram:CountryID>{x(p['land'])}</ram:CountryID></ram:PostalTradeAddress>")
    if p["elektronische_adresse"]:
        teile.append(f'<ram:URIUniversalCommunication><ram:URIID schemeID="{x(p["elektronische_adresse_schema"])}">'
                     f'{x(p["elektronische_adresse"])}</ram:URIID></ram:URIUniversalCommunication>')
    if verkaeufer:
        if p["steuernummer"]:
            teile.append(f'<ram:SpecifiedTaxRegistration><ram:ID schemeID="FC">{x(p["steuernummer"])}'
                         "</ram:ID></ram:SpecifiedTaxRegistration>")
        if p["ust_id"]:
            teile.append(f'<ram:SpecifiedTaxRegistration><ram:ID schemeID="VA">{x(p["ust_id"])}'
                         "</ram:ID></ram:SpecifiedTaxRegistration>")
    teile.append(f"</ram:{tag}>")
    return "".join(teile)


def cii_xml(r: dict) -> bytes:
    """Factur-X / ZUGFeRD 2 (UN/CEFACT CII D16B) im Profil EN 16931."""
    z = r["zahlung"]
    s = r["summen"]
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<rsm:CrossIndustryInvoice '
           'xmlns:rsm="urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100" '
           'xmlns:qdt="urn:un:unece:uncefact:data:standard:QualifiedDataType:100" '
           'xmlns:ram="urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100" '
           'xmlns:udt="urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100">',
           "<rsm:ExchangedDocumentContext><ram:GuidelineSpecifiedDocumentContextParameter>"
           f"<ram:ID>{FACTURX_GUIDELINE}</ram:ID></ram:GuidelineSpecifiedDocumentContextParameter>"
           "</rsm:ExchangedDocumentContext>",
           f"<rsm:ExchangedDocument><ram:ID>{x(r['rechnungsnummer'])}</ram:ID><ram:TypeCode>380</ram:TypeCode>"
           f"<ram:IssueDateTime>{_cii_datum(r['rechnungsdatum'])}</ram:IssueDateTime></rsm:ExchangedDocument>",
           "<rsm:SupplyChainTradeTransaction>"]
    for p in r["positionen"]:
        out.append("<ram:IncludedSupplyChainTradeLineItem>"
                   f"<ram:AssociatedDocumentLineDocument><ram:LineID>{p['nr']}</ram:LineID>"
                   "</ram:AssociatedDocumentLineDocument>"
                   f"<ram:SpecifiedTradeProduct><ram:Name>{x(p['bezeichnung'])}</ram:Name></ram:SpecifiedTradeProduct>"
                   "<ram:SpecifiedLineTradeAgreement><ram:NetPriceProductTradePrice>"
                   f"<ram:ChargeAmount>{format(p['einzelpreis'], 'f')}</ram:ChargeAmount>"
                   "</ram:NetPriceProductTradePrice></ram:SpecifiedLineTradeAgreement>"
                   f'<ram:SpecifiedLineTradeDelivery><ram:BilledQuantity unitCode="{x(p["einheit"])}">'
                   f'{format(p["menge"], "f")}</ram:BilledQuantity></ram:SpecifiedLineTradeDelivery>'
                   "<ram:SpecifiedLineTradeSettlement><ram:ApplicableTradeTax><ram:TypeCode>VAT</ram:TypeCode>"
                   f"<ram:CategoryCode>S</ram:CategoryCode><ram:RateApplicablePercent>{satz_text(p['ust_satz'])}"
                   "</ram:RateApplicablePercent></ram:ApplicableTradeTax>"
                   "<ram:SpecifiedTradeSettlementLineMonetarySummation>"
                   f"<ram:LineTotalAmount>{betrag_text(p['netto'])}</ram:LineTotalAmount>"
                   "</ram:SpecifiedTradeSettlementLineMonetarySummation></ram:SpecifiedLineTradeSettlement>"
                   "</ram:IncludedSupplyChainTradeLineItem>")
    out.append("<ram:ApplicableHeaderTradeAgreement>"
               + (f"<ram:BuyerReference>{x(r['kaeuferreferenz'])}</ram:BuyerReference>" if r["kaeuferreferenz"] else "")
               + _cii_partei("SellerTradeParty", r["verkaeufer"], True)
               + _cii_partei("BuyerTradeParty", r["kaeufer"], False)
               + "</ram:ApplicableHeaderTradeAgreement>")
    out.append("<ram:ApplicableHeaderTradeDelivery>"
               + (f"<ram:ActualDeliverySupplyChainEvent><ram:OccurrenceDateTime>{_cii_datum(r['leistungsdatum'])}"
                  "</ram:OccurrenceDateTime></ram:ActualDeliverySupplyChainEvent>" if r["leistungsdatum"] else "")
               + "</ram:ApplicableHeaderTradeDelivery>")
    out.append("<ram:ApplicableHeaderTradeSettlement>"
               + (f"<ram:PaymentReference>{x(z['verwendungszweck'])}</ram:PaymentReference>"
                  if z["verwendungszweck"] else "")
               + f"<ram:InvoiceCurrencyCode>{WAEHRUNG}</ram:InvoiceCurrencyCode>"
               + "<ram:SpecifiedTradeSettlementPaymentMeans><ram:TypeCode>58</ram:TypeCode>"
               + f"<ram:PayeePartyCreditorFinancialAccount><ram:IBANID>{x(z['iban'])}</ram:IBANID>"
               + (f"<ram:AccountName>{x(z['kontoinhaber'])}</ram:AccountName>" if z["kontoinhaber"] else "")
               + "</ram:PayeePartyCreditorFinancialAccount>"
               + (f"<ram:PayeeSpecifiedCreditorFinancialInstitution><ram:BICID>{x(z['bic'])}</ram:BICID>"
                  "</ram:PayeeSpecifiedCreditorFinancialInstitution>" if z["bic"] else "")
               + "</ram:SpecifiedTradeSettlementPaymentMeans>")
    for g in r["steuer"]:
        out.append(f"<ram:ApplicableTradeTax><ram:CalculatedAmount>{betrag_text(g['steuer'])}</ram:CalculatedAmount>"
                   f"<ram:TypeCode>VAT</ram:TypeCode><ram:BasisAmount>{betrag_text(g['basis'])}</ram:BasisAmount>"
                   f"<ram:CategoryCode>S</ram:CategoryCode><ram:RateApplicablePercent>{satz_text(g['satz'])}"
                   "</ram:RateApplicablePercent></ram:ApplicableTradeTax>")
    out.append(f"<ram:SpecifiedTradePaymentTerms><ram:DueDateDateTime>{_cii_datum(r['faelligkeitsdatum'])}"
               "</ram:DueDateDateTime></ram:SpecifiedTradePaymentTerms>")
    out.append("<ram:SpecifiedTradeSettlementHeaderMonetarySummation>"
               f"<ram:LineTotalAmount>{betrag_text(s['netto'])}</ram:LineTotalAmount>"
               f"<ram:TaxBasisTotalAmount>{betrag_text(s['netto'])}</ram:TaxBasisTotalAmount>"
               f'<ram:TaxTotalAmount currencyID="{WAEHRUNG}">{betrag_text(s["ust"])}</ram:TaxTotalAmount>'
               f"<ram:GrandTotalAmount>{betrag_text(s['brutto'])}</ram:GrandTotalAmount>"
               f"<ram:DuePayableAmount>{betrag_text(s['brutto'])}</ram:DuePayableAmount>"
               "</ram:SpecifiedTradeSettlementHeaderMonetarySummation>")
    out.append("</ram:ApplicableHeaderTradeSettlement></rsm:SupplyChainTradeTransaction></rsm:CrossIndustryInvoice>")
    return "\n".join(out).encode("utf-8")


def xml_wohlgeformt(xml: bytes) -> None:
    from xml.etree import ElementTree as ET

    ET.fromstring(xml)


# ---------------------------------------------------------------------------
# Hybrid-PDF (Factur-X / ZUGFeRD)
# ---------------------------------------------------------------------------

ICC_PROFIL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ressourcen", "sRGB2014.icc")


def output_intent_ergaenzen(pdf: bytes) -> bytes:
    """Ergänzt einen sRGB-OutputIntent (GTS_PDFA1), falls keiner vorhanden ist.

    Ohne OutputIntent sind geräteabhängige Farbräume (DeviceRGB/DeviceGray)
    in PDF/A nicht zulässig. Ein vorhandener OutputIntent bleibt unverändert.
    Der Seiteninhalt wird nicht verändert.
    """
    from pypdf import PdfWriter
    from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject, StreamObject, \
        TextStringObject

    reader = _pdf_reader(pdf)
    if "/OutputIntents" in reader.trailer["/Root"]:
        return pdf
    writer = PdfWriter(clone_from=reader)
    with open(ICC_PROFIL, "rb") as fh:
        icc = StreamObject()
        icc.set_data(fh.read())
    icc[NameObject("/N")] = NumberObject(3)
    icc_ref = writer._add_object(icc)
    intent = DictionaryObject({
        NameObject("/Type"): NameObject("/OutputIntent"),
        NameObject("/S"): NameObject("/GTS_PDFA1"),
        NameObject("/OutputConditionIdentifier"): TextStringObject("sRGB IEC61966-2.1"),
        NameObject("/Info"): TextStringObject("sRGB IEC61966-2.1"),
        NameObject("/DestOutputProfile"): icc_ref,
    })
    writer._root_object[NameObject("/OutputIntents")] = ArrayObject([writer._add_object(intent)])
    puffer = io.BytesIO()
    writer.write(puffer)
    return puffer.getvalue()


def zugferd_pdf(pdf: bytes, r: dict, xml: bytes | None = None) -> bytes:
    """Bettet das CII-XML (EN 16931) mit der Bibliothek factur-x ein.

    Vorab werden bekannte Ausschlussgründe für PDF/A-3 geprüft (nicht
    eingebettete Schriften). Die vollständige PDF/A-Prüfung erledigt der
    externe Validator (siehe validierung.py).
    """
    eig = pdf_eigenschaften(pdf)
    if eig["nicht_eingebettete_schriften"]:
        raise ERechnungFehler(
            "Aus diesem PDF kann kein normgerechtes ZUGFeRD-/Factur-X-Dokument (PDF/A-3) entstehen: "
            "folgende Schriften sind nicht eingebettet: " + ", ".join(eig["nicht_eingebettete_schriften"][:10])
            + ". Bitte das PDF in der Ausgangssoftware mit eingebetteten Schriften (idealerweise als PDF/A) "
              "erzeugen oder stattdessen XRechnung verwenden.")
    from facturx import generate_from_binary

    xml = xml or cii_xml(r)
    try:
        return generate_from_binary(
            output_intent_ergaenzen(pdf), xml, flavor="factur-x", level="en16931", check_xsd=True,
            pdf_metadata={"author": r["verkaeufer"]["name"],
                          "keywords": "Factur-X, ZUGFeRD, Rechnung",
                          "title": f"Rechnung {r['rechnungsnummer']}",
                          "subject": f"Rechnung {r['rechnungsnummer']} vom {r['rechnungsdatum'].strftime('%d.%m.%Y')}"},
            lang="de-DE", afrelationship="data")
    except Exception as e:
        raise ERechnungFehler(f"Die Factur-X-Bibliothek konnte das Hybrid-PDF nicht erzeugen: {e}")


def dateiname_basis(r: dict) -> str:
    basis = re.sub(r"[^A-Za-z0-9._-]+", "_", r["rechnungsnummer"]).strip("._") or "rechnung"
    return basis[:60]


def exportieren(pdf: bytes, daten: dict, fmt: str, *, pdf_text: str | None = None,
                sichtpruefung_bestaetigt: bool = False) -> tuple[str, str, bytes]:
    """Erzeugt die gewünschte Ausgabe. Rückgabe: (dateiname, mimetype, inhalt)."""
    if fmt not in FORMATE:
        raise ERechnungFehler(f"Unbekanntes Format '{fmt}'.")
    r = pruefe_und_berechne(daten, fmt)
    if pdf_text is None:
        pdf_text, _ = text_extrahieren(pdf)
    sichtteil_abgleichen(r, pdf_text, sichtpruefung_bestaetigt)
    basis = dateiname_basis(r)
    if fmt == "xrechnung":
        xml = ubl_xml(r)
        xml_wohlgeformt(xml)
        return f"{basis}_xrechnung.xml", "application/xml", xml
    hybrid = zugferd_pdf(pdf, r)
    if fmt == "zugferd":
        return f"{basis}_zugferd.pdf", "application/pdf", hybrid
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{basis}_xrechnung.xml", ubl_xml(r))
        zf.writestr(f"{basis}_zugferd.pdf", hybrid)
    return f"{basis}_e-rechnung.zip", "application/zip", puffer.getvalue()


# ---------------------------------------------------------------------------
# CLI-Assistent
# ---------------------------------------------------------------------------

def _schreiben_ohne_ueberschreiben(pfad: str, inhalt: bytes, original: str) -> None:
    if os.path.abspath(pfad) == os.path.abspath(original):
        raise ERechnungFehler("Die Ausgabe darf das Original nicht überschreiben.")
    try:
        with open(pfad, "xb") as fh:  # 'x': schlägt fehl, wenn die Datei existiert
            fh.write(inhalt)
    except FileExistsError:
        raise ERechnungFehler(f"'{pfad}' existiert bereits und wird nicht überschrieben.")


def _cli_fragen(daten: dict) -> dict:
    """Einfacher interaktiver Assistent für fehlende Felder."""
    def frage(text, vorgabe=""):
        antwort = input(f"{text}{f' [{vorgabe}]' if vorgabe else ''}: ").strip()
        return antwort or vorgabe

    d = copy.deepcopy(daten)
    for k, n in (("rechnungsnummer", "Rechnungsnummer"), ("rechnungsdatum", "Rechnungsdatum"),
                 ("faelligkeitsdatum", "Fälligkeitsdatum"), ("leistungsdatum", "Leistungsdatum (optional)"),
                 ("kaeuferreferenz", "Käuferreferenz/Leitweg-ID (nur laut Empfänger)")):
        d[k] = frage(n, d.get(k, ""))
    for rolle, titel in (("verkaeufer", "Verkäufer"), ("kaeufer", "Käufer")):
        for k, n in (("name", "Name"), ("strasse", "Straße"), ("plz", "PLZ"), ("ort", "Ort"),
                     ("land", "Land"), ("elektronische_adresse", "E-Mail für E-Rechnung")):
            d[rolle][k] = frage(f"{titel} {n}", d[rolle].get(k, ""))
    for k, n in (("ust_id", "USt-IdNr."), ("steuernummer", "Steuernummer")):
        d["verkaeufer"][k] = frage(f"Verkäufer {n}", d["verkaeufer"].get(k, ""))
    for k, n in (("name", "Name"), ("telefon", "Telefon"), ("email", "E-Mail")):
        d["verkaeufer"]["kontakt"][k] = frage(f"Verkäuferkontakt {n}", d["verkaeufer"]["kontakt"].get(k, ""))
    for k, n in (("iban", "IBAN"), ("bic", "BIC (optional)"), ("kontoinhaber", "Kontoinhaber (optional)")):
        d["zahlung"][k] = frage(n, d["zahlung"].get(k, ""))
    if not d["positionen"]:
        while True:
            bez = frage("Positionsbezeichnung (leer = fertig)")
            if not bez:
                break
            d["positionen"].append({"bezeichnung": bez, "menge": frage("  Menge", "1"),
                                    "einheit": frage("  Einheit (" + ", ".join(EINHEITEN) + ")", "H87"),
                                    "einzelpreis": frage("  Einzelpreis netto"),
                                    "ust_satz": frage("  USt-Satz (7/19)", "19")})
    for k, n in (("netto", "Nettosumme laut PDF"), ("ust", "USt laut PDF"), ("brutto", "Bruttosumme laut PDF")):
        d["summen_pdf"][k] = frage(n, d["summen_pdf"].get(k, ""))
    return d


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Eigene PDF-Rechnung in XRechnung/ZUGFeRD umwandeln.")
    sub = ap.add_subparsers(dest="befehl", required=True)
    a = sub.add_parser("lesen", help="Text extrahieren und Vorschläge als JSON ausgeben")
    a.add_argument("pdf")
    a.add_argument("--json", help="Vorschläge in diese Datei schreiben (wird nicht überschrieben)")
    b = sub.add_parser("export", help="E-Rechnung aus PDF und geprüften JSON-Daten erzeugen")
    b.add_argument("pdf")
    b.add_argument("--daten", help="JSON-Datei mit Rechnungsdaten; ohne Angabe interaktiv")
    b.add_argument("--format", choices=FORMATE, default="zip")
    b.add_argument("--ausgabe", help="Ausgabedatei (Standard: neben dem PDF)")
    b.add_argument("--sichtpruefung-bestaetigt", action="store_true",
                   help="bei PDF ohne Textschicht: Abgleich mit dem Sichtteil bestätigt")
    args = ap.parse_args(argv)

    try:
        with open(args.pdf, "rb") as fh:
            pdf = fh.read()
        if args.befehl == "lesen":
            ergebnis = pdf_lesen(pdf)
            ausgabe = json.dumps({k: v for k, v in ergebnis.items() if k != "text"}, ensure_ascii=False, indent=2)
            if args.json:
                _schreiben_ohne_ueberschreiben(args.json, ausgabe.encode("utf-8"), args.pdf)
            else:
                print(ausgabe)
            return 0
        if args.daten:
            with open(args.daten, encoding="utf-8") as fh:
                daten = json.load(fh)
        else:
            ergebnis = pdf_lesen(pdf)
            for h in ergebnis["hinweise"]:
                print("Hinweis:", h)
            daten = _cli_fragen(ergebnis["daten"])
        name, _mime, inhalt = exportieren(pdf, daten, args.format,
                                          sichtpruefung_bestaetigt=args.sichtpruefung_bestaetigt)
        ziel = args.ausgabe or os.path.join(os.path.dirname(os.path.abspath(args.pdf)), name)
        _schreiben_ohne_ueberschreiben(ziel, inhalt, args.pdf)
        print(f"Geschrieben: {ziel}")
        print("Hinweis: Vor dem Versand mit einem Validator prüfen (siehe README).")
        return 0
    except ERechnungFehler as e:
        for m in e.meldungen:
            print("Fehler:", m, file=sys.stderr)
        return 2
    except (OSError, json.JSONDecodeError) as e:
        print("Fehler:", e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
