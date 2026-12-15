"""Prüfung mit echten Validatoren. Wird übersprungen, wenn kein Validator
eingerichtet ist (ERECHNUNG_MUSTANG_JAR bzw. ERECHNUNG_KOSIT_JAR/_CONFIG)."""

import pytest

import pdf_zu_erechnung as k
import testdaten as t
import validierung as v

mustang = pytest.mark.skipif(not v.mustang_verfuegbar(), reason="ERECHNUNG_MUSTANG_JAR nicht gesetzt")
kosit = pytest.mark.skipif(not v.kosit_verfuegbar(), reason="KoSIT-Validator/Konfiguration nicht eingerichtet")


@pytest.fixture(scope="module")
def pdf():
    return t.rechnung_pdf()


@mustang
def test_mustang_xrechnung_gueltig(pdf):
    _n, _m, xml = k.exportieren(pdf, t.daten(), "xrechnung")
    erg = v.mustang_pruefen(xml, "xml")
    assert erg.gueltig, erg.meldungen
    assert "xrechnung_3.0" in erg.bericht


@mustang
def test_mustang_zugferd_gueltig(pdf):
    _n, _m, hybrid = k.exportieren(pdf, t.daten(), "zugferd")
    erg = v.mustang_pruefen(hybrid, "pdf")
    assert erg.gueltig, erg.meldungen
    assert 'isCompliant="true"' in erg.bericht and "PDF/A-3" in erg.bericht


@mustang
def test_mustang_erkennt_fehlerhaftes_xml(pdf):
    _n, _m, xml = k.exportieren(pdf, t.daten(), "xrechnung")
    kaputt = xml.replace(b"<cbc:PayableAmount currencyID=\"EUR\">375.87", b"<cbc:PayableAmount currencyID=\"EUR\">999.00")
    erg = v.mustang_pruefen(kaputt, "xml")
    assert not erg.gueltig


@mustang
def test_mustang_erkennt_pdfa_fehler(pdf):
    """Ohne OutputIntent ist das Hybrid-PDF nicht PDF/A-3-konform. Der Bericht
    nennt dann insgesamt 'valid', der PDF-Teil aber 'invalid'; die Auswertung
    muss das als ungültig erkennen."""
    from facturx import generate_from_binary

    r = k.pruefe_und_berechne(t.daten())
    ohne_intent = generate_from_binary(pdf, k.cii_xml(r), flavor="factur-x", level="en16931")
    erg = v.mustang_pruefen(ohne_intent, "pdf")
    assert not erg.gueltig
    assert any("PDF/A" in m for m in erg.meldungen)


def test_berichtsauswertung_teilstatus():
    bericht = """<validation><pdf><report><jobs><job><validationReport isCompliant="false" profileName="PDF/A-3b">
    <details><rule clause="6.2.4.3" testNumber="4" status="failed" failedChecks="2"><description>DeviceGray</description>
    </rule></details></validationReport></job></jobs></report><summary status="invalid"/></pdf>
    <xml><summary status="valid"/></xml><summary status="valid"/></validation>"""
    gueltig, meldungen = v.mustang_bericht_auswerten(bericht)
    assert not gueltig and "6.2.4.3" in meldungen[1]


@kosit
def test_kosit_xrechnung_gueltig(pdf):
    _n, _m, xml = k.exportieren(pdf, t.daten(), "xrechnung")
    erg = v.kosit_pruefen(xml)
    assert erg.gueltig, erg.meldungen
