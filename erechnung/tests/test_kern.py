import io
import os
import zipfile
from decimal import Decimal
from xml.etree import ElementTree as ET

import pytest

import pdf_zu_erechnung as k
import testdaten as t

NS_UBL = {"cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
          "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"}
NS_CII = {"ram": "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100",
          "rsm": "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"}


@pytest.fixture(scope="module")
def pdf():
    return t.rechnung_pdf()


def test_text_und_vorschlaege(pdf):
    e = k.pdf_lesen(pdf)
    assert e["textschicht"] is True
    assert e["sha256"] == k.sha256_hex(pdf)
    v = e["vorschlaege"]
    assert v["rechnungsnummer"] == "RE-2026-0042"
    assert v["rechnungsdatum"] == "2026-12-01"
    assert v["faelligkeitsdatum"] == "2026-12-15"
    assert v["leistungsdatum"] == "2026-11-30"
    assert v["zahlung.iban"] == t.TEST_IBAN
    assert v["verkaeufer.ust_id"] == "DE123456789"
    assert (v["summen_pdf.netto"], v["summen_pdf.ust"], v["summen_pdf.brutto"]) == ("319.88", "55.99", "375.87")
    # Käuferreferenz wird nie vorgeschlagen
    assert e["daten"]["kaeuferreferenz"] == ""
    assert e["daten"]["positionen"] == []


def test_mehrdeutige_werte_werden_nicht_vorgeschlagen():
    text = "Rechnungsnummer: A-1\nRechnungsnummer: B-2\nGesamtbetrag: 10,00 EUR\nGesamtbetrag: 12,00 EUR"
    v = k.vorschlaege(text)["felder"]
    assert "rechnungsnummer" not in v
    assert "summen_pdf.brutto" not in v


def test_scan_ohne_textschicht():
    e = k.pdf_lesen(t.scan_pdf())
    assert e["textschicht"] is False
    assert "keine (ausreichende) Textschicht" in e["hinweise"][0]
    assert e["vorschlaege"] == {}


def test_berechnung_gemischte_steuersaetze():
    r = k.pruefe_und_berechne(t.daten())
    assert [(g["satz"], g["basis"], g["steuer"]) for g in r["steuer"]] == [
        (Decimal("7"), Decimal("39.90"), Decimal("2.79")),
        (Decimal("19"), Decimal("279.98"), Decimal("53.20")),
    ]
    assert r["summen"] == {"netto": Decimal("319.88"), "ust": Decimal("55.99"), "brutto": Decimal("375.87")}


def test_kaufmaennische_rundung_je_steuersatz():
    d = t.daten()
    d["positionen"] = [{"bezeichnung": "A", "menge": "1", "einheit": "H87", "einzelpreis": "0.125", "ust_satz": "19"},
                       {"bezeichnung": "B", "menge": "3", "einheit": "H87", "einzelpreis": "0.3333", "ust_satz": "19"}]
    # 0.13 + 1.00 = 1.13 -> USt 0.2147 -> 0.21
    d["summen_pdf"] = {"netto": "1,13", "ust": "0,21", "brutto": "1,34"}
    r = k.pruefe_und_berechne(d)
    assert r["summen"]["brutto"] == Decimal("1.34")


@pytest.mark.parametrize("eingabe,erwartet", [
    ("1.234,56", "1234.56"), ("1234,56", "1234.56"), ("1234.56", "1234.56"), ("0.125", "0.125"),
    ("1.234.567", "1234567"), ("12", "12"), (" 7 ", "7"),
])
def test_zahlen_einlesen(eingabe, erwartet):
    f = []
    assert k.zahl(eingabe, "x", f, max_nachkomma=4) == Decimal(erwartet), f


def test_summenabweichung_bricht_ab():
    d = t.daten()
    d["summen_pdf"]["brutto"] = "375.88"
    with pytest.raises(k.ERechnungFehler) as e:
        k.pruefe_und_berechne(d)
    assert any("Bruttosumme: berechnet 375,87 €, im PDF 375,88 €" in m for m in e.value.meldungen)


@pytest.mark.parametrize("pfad,wert,erwartet", [
    ("rechnungsnummer", "", "Rechnungsnummer: Angabe fehlt."),
    ("kaeuferreferenz", "", "Käuferreferenz"),
    ("zahlung.iban", "DE02120300000000202052", "IBAN ist ungültig"),
    ("verkaeufer.ust_id", "DE12345", "USt-IdNr. hat kein gültiges Format"),
    ("verkaeufer.kontakt.telefon", "", "Verkäuferkontakt: Telefon fehlt"),
    ("kaeufer.elektronische_adresse", "", "Käufer: elektronische Adresse fehlt"),
    ("rechnungsdatum", "31.02.2026", "kein gültiges Datum"),
    ("faelligkeitsdatum", "2026-11-01", "liegt vor dem Rechnungsdatum"),
    ("waehrung", "USD", "nur EUR"),
])
def test_pflichtfelder_und_formate(pfad, wert, erwartet):
    d = t.daten()
    k_ = d
    teile = pfad.split(".")
    for teil in teile[:-1]:
        k_ = k_[teil]
    k_[teile[-1]] = wert
    with pytest.raises(k.ERechnungFehler) as e:
        k.pruefe_und_berechne(d, "xrechnung")
    assert any(erwartet in m for m in e.value.meldungen), e.value.meldungen


def test_zugferd_braucht_keine_xrechnung_zusatzfelder():
    d = t.daten()
    d["kaeuferreferenz"] = ""
    d["kaeufer"]["elektronische_adresse"] = ""
    d["verkaeufer"]["kontakt"] = {"name": "", "telefon": "", "email": ""}
    k.pruefe_und_berechne(d, "zugferd")
    with pytest.raises(k.ERechnungFehler):
        k.pruefe_und_berechne(d, "xrechnung")


@pytest.mark.parametrize("pos,erwartet", [
    ({"ust_satz": "16"}, "nur 7 % oder 19 %"),
    ({"menge": "-1"}, "muss größer als 0"),
    ({"einzelpreis": "abc"}, "keine gültige Zahl"),
    ({"einheit": "XYZ"}, "Einheit 'XYZ'"),
    ({"einzelpreis": 12.5}, "nicht als Gleitkommazahl"),
    ({"einzelpreis": "1.250"}, "mehrdeutig"),
    ({"einzelpreis": "1,23456"}, "höchstens 4 Nachkommastellen"),
])
def test_positionspruefung(pos, erwartet):
    d = t.daten()
    d["positionen"][0].update(pos)
    with pytest.raises(k.ERechnungFehler) as e:
        k.pruefe_und_berechne(d)
    assert any(erwartet in m for m in e.value.meldungen), e.value.meldungen


def test_ubl_inhalt():
    r = k.pruefe_und_berechne(t.daten())
    root = ET.fromstring(k.ubl_xml(r))
    assert root.findtext("cbc:CustomizationID", namespaces=NS_UBL) == k.XRECHNUNG_CUSTOMIZATION
    assert root.findtext("cbc:BuyerReference", namespaces=NS_UBL) == "04011000-12345-67"
    assert root.findtext("cac:LegalMonetaryTotal/cbc:PayableAmount", namespaces=NS_UBL) == "375.87"
    assert len(root.findall("cac:TaxTotal/cac:TaxSubtotal", NS_UBL)) == 2
    assert len(root.findall("cac:InvoiceLine", NS_UBL)) == 3


def test_ubl_ohne_kaeuferreferenz_hat_keinen_platzhalter():
    d = t.daten()
    d["kaeuferreferenz"] = ""
    r = k.pruefe_und_berechne(d, "zugferd")
    assert b"BuyerReference" not in k.ubl_xml(r)
    assert b"BuyerReference" not in k.cii_xml(r)


def test_xml_escaping():
    d = t.daten()
    d["kaeufer"]["name"] = 'A & B <"GmbH">'
    r = k.pruefe_und_berechne(d)
    for xml in (k.ubl_xml(r), k.cii_xml(r)):
        ET.fromstring(xml)
        assert b"A &amp; B &lt;&quot;GmbH&quot;&gt;" in xml


def test_cii_xsd_factur_x():
    from facturx import xml_check_xsd

    r = k.pruefe_und_berechne(t.daten())
    assert xml_check_xsd(k.cii_xml(r), flavor="factur-x", level="en16931")


def test_hybrid_ende_zu_ende_mit_echter_bibliothek(pdf):
    from facturx import get_xml_from_pdf
    from pypdf import PdfReader

    name, mime, hybrid = k.exportieren(pdf, t.daten(), "zugferd")
    assert name == "RE-2026-0042_zugferd.pdf" and mime == "application/pdf"
    xml_name, xml = get_xml_from_pdf(hybrid, check_xsd=True)
    assert xml_name == "factur-x.xml"
    root = ET.fromstring(xml)
    assert root.findtext(".//ram:GuidelineSpecifiedDocumentContextParameter/ram:ID", namespaces=NS_CII) \
        == "urn:cen.eu:en16931:2017"
    assert root.findtext(".//ram:GrandTotalAmount", namespaces=NS_CII) == "375.87"
    reader = PdfReader(io.BytesIO(hybrid))
    katalog = reader.trailer["/Root"]
    assert "/OutputIntents" in katalog and "/Metadata" in katalog
    assert b"pdfaid:part>3<" in katalog["/Metadata"].get_object().get_data()
    # Sichtteil unverändert übernommen
    assert "Gesamtbetrag: 375,87 EUR" in reader.pages[0].extract_text()


def test_nicht_eingebettete_schrift_wird_abgelehnt():
    pdf = t.rechnung_pdf(eingebettet=False)
    with pytest.raises(k.ERechnungFehler) as e:
        k.exportieren(pdf, t.daten(), "zugferd")
    assert "nicht eingebettet: Helvetica" in e.value.meldungen[0]
    # XRechnung bleibt möglich
    assert k.exportieren(pdf, t.daten(), "xrechnung")[0].endswith(".xml")


def test_zip_enthaelt_beide_dateien(pdf):
    name, mime, inhalt = k.exportieren(pdf, t.daten(), "zip")
    assert name == "RE-2026-0042_e-rechnung.zip"
    with zipfile.ZipFile(io.BytesIO(inhalt)) as zf:
        assert sorted(zf.namelist()) == ["RE-2026-0042_xrechnung.xml", "RE-2026-0042_zugferd.pdf"]


def test_sichtteil_abgleich(pdf):
    d = t.daten()
    d["rechnungsnummer"] = "RE-2026-9999"
    with pytest.raises(k.ERechnungFehler) as e:
        k.exportieren(pdf, d, "xrechnung")
    assert any("kommt im PDF-Text nicht vor" in m for m in e.value.meldungen)


def test_scan_braucht_bestaetigung():
    scan = t.scan_pdf()
    with pytest.raises(k.ERechnungFehler) as e:
        k.exportieren(scan, t.daten(), "xrechnung")
    assert "keine Textschicht" in e.value.meldungen[0]
    assert k.exportieren(scan, t.daten(), "xrechnung", sichtpruefung_bestaetigt=True)


@pytest.mark.parametrize("daten,erwartet", [
    (b"", "leer"),
    (b"<html>keine pdf</html>", "keine PDF-Datei"),
    (b"%PDF-1.4\nkaputt", "konnte nicht gelesen werden"),
])
def test_ungueltige_pdfs(daten, erwartet):
    with pytest.raises(k.ERechnungFehler) as e:
        k.pdf_lesen(daten)
    assert erwartet in e.value.meldungen[0]


def test_zu_grosses_pdf():
    with pytest.raises(k.ERechnungFehler):
        k.pdf_pruefen_grundlegend(b"%PDF-" + b"0" * k.MAX_PDF_BYTES)


def test_cli_ueberschreibt_nichts(tmp_path, pdf):
    import json

    quelle = tmp_path / "rechnung.pdf"
    quelle.write_bytes(pdf)
    daten = tmp_path / "daten.json"
    daten.write_text(json.dumps(t.daten()), encoding="utf-8")
    assert k.main(["export", str(quelle), "--daten", str(daten), "--format", "xrechnung"]) == 0
    ziel = tmp_path / "RE-2026-0042_xrechnung.xml"
    assert ziel.exists()
    vorher = ziel.read_bytes()
    # zweiter Lauf: Datei existiert -> Abbruch, nichts überschrieben
    assert k.main(["export", str(quelle), "--daten", str(daten), "--format", "xrechnung"]) == 2
    assert ziel.read_bytes() == vorher
    # Ausgabe auf das Original -> Abbruch
    assert k.main(["export", str(quelle), "--daten", str(daten), "--format", "zugferd",
                   "--ausgabe", str(quelle)]) == 2
    assert quelle.read_bytes() == pdf


def test_dateiname_ohne_pfadanteile():
    d = t.daten()
    d["rechnungsnummer"] = "../../etc/passwd"
    r = k.pruefe_und_berechne(d)
    assert "/" not in k.dateiname_basis(r) and not k.dateiname_basis(r).startswith(".")


def test_iban_pruefung():
    assert k.iban_gueltig("DE02 1203 0000 0000 2020 51")
    assert not k.iban_gueltig("DE02120300000000202050")
    assert not k.iban_gueltig("DE0212030000000020205")


def test_icc_profil_vorhanden():
    assert os.path.getsize(k.ICC_PROFIL) > 1000
