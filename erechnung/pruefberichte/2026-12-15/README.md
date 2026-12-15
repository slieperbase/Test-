# Prüfbericht 2026-12-15

Synthetische Testrechnung `RE-2026-0042` (tests/testdaten.py), keine echten Daten.

## Versionen

- E-Rechnung Studio 0.1.0, Python 3.13.18
- pypdf 6.17.0, factur-x 7.10, lxml 6.1.3
- Java: openjdk version "21.0.13.1" 2026-11-17
- Mustang: Mustang-CLI-2.27.0.jar

## Ergebnisse

| Datei | SHA-256 | Werkzeug | Ergebnis | Details |
|---|---|---|---|---|
| RE-2026-0042_xrechnung.xml | 5aaaa69f99397639… | Mustang | gültig | Schematron urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0: 92 Regeln, 0 Fehler ([Bericht](mustang_xrechnung.xml)) |
| RE-2026-0042_zugferd.pdf | d06e66243c0547e3… | Mustang | gültig | PDF/A-3b validation profile: konform; Schematron urn:cen.eu:en16931:2017: 223 Regeln, 0 Fehler; veraPDF 1.30.4 ([Bericht](mustang_zugferd.xml)) |

**Offen:** Prüfung mit dem offiziellen KoSIT-Validator und der XRechnung-Konfiguration (siehe pruefung/kosit_einrichten.sh).
