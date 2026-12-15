"""Tests der HTTP-Schnittstelle über WSGI, ohne laufenden Server."""

import io
import json
import uuid
import zipfile

import pytest

import app
import pdf_zu_erechnung as k
import testdaten as t


@pytest.fixture(autouse=True)
def ohne_validator(monkeypatch):
    # Validator-Tests laufen separat (test_validierung.py)
    monkeypatch.setenv("ERECHNUNG_VALIDIERUNG", "aus")
    monkeypatch.delenv("ERECHNUNG_MUSTANG_JAR", raising=False)
    monkeypatch.delenv("ERECHNUNG_KOSIT_JAR", raising=False)


@pytest.fixture(scope="module")
def pdf():
    return t.rechnung_pdf()


def anfrage(methode, pfad, body=b"", ctype="", headers=None):
    environ = {
        "REQUEST_METHOD": methode, "PATH_INFO": pfad, "CONTENT_TYPE": ctype,
        "CONTENT_LENGTH": str(len(body)), "wsgi.input": io.BytesIO(body),
        "HTTP_X_ERECHNUNG": "1",
    }
    environ.update(headers or {})
    status = {}

    def start_response(s, h):
        status["s"], status["h"] = s, dict(h)

    inhalt = b"".join(app.anwendung(environ, start_response))
    return int(status["s"].split()[0]), status["h"], inhalt


def multipart(felder: dict):
    grenze = uuid.uuid4().hex
    teile = []
    for name, wert in felder.items():
        if isinstance(wert, str):
            wert = wert.encode("utf-8")
        dateiname = '; filename="x.pdf"' if name == "pdf" else ""
        teile.append(f'--{grenze}\r\nContent-Disposition: form-data; name="{name}"{dateiname}\r\n'
                     f'Content-Type: application/octet-stream\r\n\r\n'.encode() + wert + b"\r\n")
    return b"".join(teile) + f"--{grenze}--\r\n".encode(), f"multipart/form-data; boundary={grenze}"


def export(pdf, fmt="xrechnung", daten=None, sha=None, **extra):
    felder = {"pdf": pdf, "sha256": sha or k.sha256_hex(pdf), "format": fmt,
              "daten": json.dumps(daten or t.daten())}
    felder.update(extra)
    body, ctype = multipart(felder)
    return anfrage("POST", "/api/export", body, ctype)


def test_startseite_und_sicherheitsheader():
    s, h, b = anfrage("GET", "/")
    assert s == 200 and b"E-Rechnung Studio" in b
    assert "frame-ancestors 'none'" in h["Content-Security-Policy"]
    assert h["X-Content-Type-Options"] == "nosniff"
    for p in ("/app.js", "/app.css"):
        assert anfrage("GET", p)[0] == 200


@pytest.mark.parametrize("pfad", ["/../app.py", "/static/../app.py", "/app.py", "/etc/passwd"])
def test_keine_beliebigen_dateien(pfad):
    assert anfrage("GET", pfad)[0] == 404


def test_status():
    s, _h, b = anfrage("GET", "/api/status")
    j = json.loads(b)
    assert s == 200 and j["validierung_pflicht"] is False and "HUR" in j["einheiten"]


def test_lesen(pdf):
    body, ctype = multipart({"pdf": pdf})
    s, _h, b = anfrage("POST", "/api/lesen", body, ctype)
    j = json.loads(b)
    assert s == 200
    assert j["sha256"] == k.sha256_hex(pdf)
    assert j["daten"]["rechnungsnummer"] == "RE-2026-0042"


def test_lesen_ohne_pdf_datei():
    body, ctype = multipart({"pdf": b"GIF89a..."})
    s, _h, b = anfrage("POST", "/api/lesen", body, ctype)
    assert s == 422 and "keine PDF-Datei" in json.loads(b)["fehler"][0]


def test_lesen_ohne_kennung_abgelehnt(pdf):
    body, ctype = multipart({"pdf": pdf})
    s, _h, _b = anfrage("POST", "/api/lesen", body, ctype, {"HTTP_X_ERECHNUNG": ""})
    assert s == 403


def test_zu_gross():
    s, _h, b = anfrage("POST", "/api/lesen", b"", "multipart/form-data; boundary=x",
                       {"CONTENT_LENGTH": str(app.MAX_BODY + 1)})
    assert s == 413


def test_falscher_content_type():
    s, _h, _b = anfrage("POST", "/api/lesen", b"%PDF-1.4", "application/pdf")
    assert s == 415


def test_get_auf_api_post():
    assert anfrage("GET", "/api/export")[0] == 405


def test_pruefen_ok():
    body = json.dumps({"daten": t.daten(), "format": "zip"}).encode()
    s, _h, b = anfrage("POST", "/api/pruefen", body, "application/json")
    j = json.loads(b)
    assert s == 200 and j["summen"]["brutto"] == "375.87"
    assert j["summen"]["steuer"] == [{"satz": "7", "basis": "39.90", "steuer": "2.79"},
                                     {"satz": "19", "basis": "279.98", "steuer": "53.20"}]


def test_pruefen_summenabweichung():
    d = t.daten()
    d["summen_pdf"]["ust"] = "56.00"
    s, _h, b = anfrage("POST", "/api/pruefen", json.dumps({"daten": d}).encode(), "application/json")
    assert s == 422 and "weichen vom PDF ab" in json.loads(b)["fehler"][0]


@pytest.mark.parametrize("body", [b"{kaputt", b"[]", json.dumps({"daten": "text"}).encode(),
                                  json.dumps({"daten": {}, "format": "pdf"}).encode()])
def test_pruefen_ungueltige_anfragen(body):
    s, _h, b = anfrage("POST", "/api/pruefen", body, "application/json")
    assert s in (400, 422)
    assert json.loads(b)["ok"] is False


def test_export_xrechnung(pdf):
    s, h, b = export(pdf, "xrechnung")
    assert s == 200
    assert h["Content-Disposition"] == 'attachment; filename="RE-2026-0042_xrechnung.xml"'
    assert b"<cbc:PayableAmount currencyID=\"EUR\">375.87</cbc:PayableAmount>" in b
    assert "nicht geprüft" in h["X-ERechnung-Validierung"]


def test_export_zugferd(pdf):
    from facturx import get_xml_from_pdf

    s, h, b = export(pdf, "zugferd")
    assert s == 200 and h["Content-Type"] == "application/pdf"
    assert b"375.87" in get_xml_from_pdf(b)[1]


def test_export_zip(pdf):
    s, _h, b = export(pdf, "zip")
    assert s == 200
    assert len(zipfile.ZipFile(io.BytesIO(b)).namelist()) == 2


def test_export_hash_manipuliert(pdf):
    s, _h, b = export(pdf, sha="0" * 64)
    assert s == 409 and "SHA-256" in json.loads(b)["fehler"][0]


def test_export_anderes_pdf_mit_altem_hash(pdf):
    anderes = t.rechnung_pdf(eingebettet=False)
    s, _h, _b = export(anderes, sha=k.sha256_hex(pdf))
    assert s == 409


def test_export_summen_manipuliert(pdf):
    d = t.daten()
    d["positionen"][0]["einzelpreis"] = "1.00"
    s, _h, b = export(pdf, daten=d)
    assert s == 422 and "weichen vom PDF ab" in json.loads(b)["fehler"][0]


def test_export_pflichtfeld_fehlt(pdf):
    d = t.daten()
    d["verkaeufer"]["name"] = ""
    s, _h, b = export(pdf, daten=d)
    assert s == 422 and "Verkäufer: Name fehlt." in json.loads(b)["fehler"]


def test_export_unbekanntes_format(pdf):
    assert export(pdf, fmt="../../x")[0] == 400


def test_export_ungueltiges_json(pdf):
    body, ctype = multipart({"pdf": pdf, "sha256": k.sha256_hex(pdf), "format": "xrechnung", "daten": "{"})
    assert anfrage("POST", "/api/export", body, ctype)[0] == 400


def test_export_doppelte_felder(pdf):
    body, ctype = multipart({"pdf": pdf})
    grenze = ctype.split("boundary=")[1]
    body = body.replace(f"--{grenze}--".encode(),
                        f'--{grenze}\r\nContent-Disposition: form-data; name="pdf"\r\n\r\nx\r\n--{grenze}--'.encode())
    assert anfrage("POST", "/api/export", body, ctype)[0] == 400


def test_export_scan_braucht_bestaetigung():
    scan = t.scan_pdf()
    s, _h, b = export(scan)
    assert s == 422 and "keine Textschicht" in json.loads(b)["fehler"][0]
    assert export(scan, sichtpruefung_bestaetigt="1")[0] == 200


def test_validierung_pflicht_ohne_validator(pdf, monkeypatch):
    monkeypatch.setenv("ERECHNUNG_VALIDIERUNG", "pflicht")
    s, _h, b = export(pdf)
    assert s == 503 and "keine Datei ausgegeben" in json.loads(b)["fehler"][0]


def test_validierungsfehler_verhindert_auslieferung(pdf, monkeypatch):
    import validierung

    monkeypatch.setattr(validierung, "pruefen", lambda daten, art: [
        validierung.Pruefergebnis("Test", False, ["BR-XX: kaputt"])])
    s, _h, b = export(pdf, "zugferd")
    fehler = json.loads(b)["fehler"]
    assert s == 422 and "nicht normkonform" in fehler[0] and "BR-XX: kaputt" in fehler


def test_interner_fehler_ohne_details(pdf, monkeypatch, capsys):
    def kaputt(*a, **kw):
        raise RuntimeError("Geheimer Rechnungsinhalt")

    monkeypatch.setattr(k, "pdf_lesen", kaputt)
    body, ctype = multipart({"pdf": pdf})
    s, _h, b = anfrage("POST", "/api/lesen", body, ctype)
    assert s == 500 and b"Geheimer" not in b
    assert "Geheimer" not in capsys.readouterr().err
