"""Synthetische Testrechnung (keine echten Kundendaten).

Erzeugt ein PDF mit eingebetteter Schrift (DejaVu Sans) sowie die passenden
JSON-Daten. Zusätzlich ein "Scan" ohne Textschicht und ein PDF mit nicht
eingebetteter Standardschrift.
"""

from __future__ import annotations

import copy
import io
import os

SCHRIFT_KANDIDATEN = [
    os.environ.get("ERECHNUNG_TEST_SCHRIFT", ""),
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
]


def schrift() -> str:
    for p in SCHRIFT_KANDIDATEN:
        if p and os.path.exists(p):
            return p
    raise RuntimeError("DejaVuSans.ttf nicht gefunden; ERECHNUNG_TEST_SCHRIFT setzen.")


# IBAN aus dem Beispielbestand der Deutschen Bundesbank (Prüfziffer gültig, kein echtes Konto).
TEST_IBAN = "DE02120300000000202051"

DATEN = {
    "rechnungsnummer": "RE-2026-0042",
    "rechnungsdatum": "2026-12-01",
    "faelligkeitsdatum": "2026-12-15",
    "leistungsdatum": "2026-11-30",
    "waehrung": "EUR",
    "kaeuferreferenz": "04011000-12345-67",
    "verkaeufer": {
        "name": "Muster Werkstatt GmbH", "strasse": "Beispielweg 1", "plz": "10115", "ort": "Berlin",
        "land": "DE", "elektronische_adresse": "rechnung@muster-werkstatt.example",
        "elektronische_adresse_schema": "EM", "ust_id": "DE123456789", "steuernummer": "",
        "kontakt": {"name": "Erika Muster", "telefon": "+49 30 1234567", "email": "erika@muster-werkstatt.example"},
    },
    "kaeufer": {
        "name": "Testamt Musterstadt", "strasse": "Amtsplatz 5", "plz": "20095", "ort": "Hamburg",
        "land": "DE", "elektronische_adresse": "eingang@testamt.example", "elektronische_adresse_schema": "EM",
    },
    "zahlung": {"iban": TEST_IBAN, "bic": "", "kontoinhaber": "Muster Werkstatt GmbH",
                "verwendungszweck": "RE-2026-0042"},
    "positionen": [
        {"bezeichnung": "Wartung Heizungsanlage", "menge": "3", "einheit": "HUR", "einzelpreis": "85.00",
         "ust_satz": "19"},
        {"bezeichnung": "Dichtungssatz", "menge": "2", "einheit": "H87", "einzelpreis": "12.49", "ust_satz": "19"},
        {"bezeichnung": "Fachbuch Heizungstechnik", "menge": "1", "einheit": "H87", "einzelpreis": "39.90",
         "ust_satz": "7"},
    ],
    # 255,00 + 24,98 = 279,98 -> 53,20 USt; 39,90 -> 2,79 USt
    "summen_pdf": {"netto": "319.88", "ust": "55.99", "brutto": "375.87"},
}


def daten() -> dict:
    return copy.deepcopy(DATEN)


def rechnung_pdf(d: dict | None = None, *, eingebettet: bool = True) -> bytes:
    from fpdf import FPDF

    d = d or DATEN
    pdf = FPDF(format="A4")
    pdf.set_creator("Synthetische Testrechnung")
    pdf.add_page()
    if eingebettet:
        pdf.add_font("DejaVu", "", schrift())
        f = "DejaVu"
    else:
        f = "Helvetica"  # Standard-14-Schrift, wird nicht eingebettet
    pdf.set_font(f, size=10)
    v, k = d["verkaeufer"], d["kaeufer"]

    def zeile(text, h=5):
        pdf.cell(0, h, text, new_x="LMARGIN", new_y="NEXT")

    zeile(f"{v['name']} · {v['strasse']} · {v['plz']} {v['ort']}")
    zeile("")
    for t in (k["name"], k["strasse"], f"{k['plz']} {k['ort']}"):
        zeile(t)
    zeile("")
    pdf.set_font(f, size=14)
    zeile("Rechnung", 8)
    pdf.set_font(f, size=10)
    def de(iso):
        j, m, t = iso.split("-")
        return f"{t}.{m}.{j}"
    zeile(f"Rechnungsnummer: {d['rechnungsnummer']}")
    zeile(f"Rechnungsdatum: {de(d['rechnungsdatum'])}")
    zeile(f"Leistungsdatum: {de(d['leistungsdatum'])}")
    zeile("")
    def betrag(s):
        from decimal import Decimal
        w = Decimal(s).quantize(Decimal("0.01"))
        return f"{w:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    pdf.cell(80, 6, "Bezeichnung"); pdf.cell(25, 6, "Menge"); pdf.cell(30, 6, "Einzelpreis")
    pdf.cell(15, 6, "USt"); pdf.cell(30, 6, "Netto", new_x="LMARGIN", new_y="NEXT")
    from decimal import Decimal
    for p in d["positionen"]:
        netto = (Decimal(p["menge"]) * Decimal(p["einzelpreis"])).quantize(Decimal("0.01"))
        pdf.cell(80, 6, p["bezeichnung"]); pdf.cell(25, 6, p["menge"]); pdf.cell(30, 6, betrag(p["einzelpreis"]))
        pdf.cell(15, 6, f"{p['ust_satz']} %"); pdf.cell(30, 6, betrag(str(netto)), new_x="LMARGIN", new_y="NEXT")
    zeile("")
    s = d["summen_pdf"]
    zeile(f"Nettobetrag: {betrag(s['netto'])} EUR")
    zeile(f"USt 19 % auf {betrag('279.98')}: 53,20 EUR")
    zeile(f"USt 7 % auf {betrag('39.90')}: 2,79 EUR")
    zeile(f"Gesamtbetrag: {betrag(s['brutto'])} EUR")
    zeile("")
    zeile(f"Zahlbar bis {de(d['faelligkeitsdatum'])} ohne Abzug.")
    zeile(f"IBAN: {d['zahlung']['iban'][:4]} {d['zahlung']['iban'][4:8]} {d['zahlung']['iban'][8:12]} "
          f"{d['zahlung']['iban'][12:16]} {d['zahlung']['iban'][16:20]} {d['zahlung']['iban'][20:]}")
    zeile(f"USt-IdNr.: {v['ust_id']}")
    zeile("Synthetische Testrechnung ohne echte Daten.")
    return bytes(pdf.output())


def scan_pdf() -> bytes:
    """Bild-PDF ohne Textschicht (simuliert einen Scan)."""
    from fpdf import FPDF

    import struct, zlib

    breite, hoehe = 200, 100
    roh = b"".join(b"\x00" + bytes([200]) * breite for _ in range(hoehe))
    def chunk(typ, daten):
        return struct.pack(">I", len(daten)) + typ + daten + struct.pack(">I", zlib.crc32(typ + daten) & 0xFFFFFFFF)
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", breite, hoehe, 8, 0, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(roh)) + chunk(b"IEND", b""))
    pdf = FPDF(format="A4")
    pdf.add_page()
    pdf.image(io.BytesIO(png), x=10, y=10, w=190)
    return bytes(pdf.output())


if __name__ == "__main__":
    import sys

    ziel = sys.argv[1] if len(sys.argv) > 1 else "testrechnung.pdf"
    with open(ziel, "xb") as fh:
        fh.write(rechnung_pdf())
    print(ziel)
