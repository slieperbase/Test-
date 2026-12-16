// Ende-zu-Ende-Test der Browser-Oberfläche mit Playwright (Chromium).
// Aufruf: node tests/e2e/browser_ablauf.cjs <basis-url> <testrechnung.pdf> <scan.pdf> <ausgabeordner>
// Erwartet einen laufenden Server (siehe README, Abschnitt Tests).
"use strict";
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

const [basis, pdfPfad, scanPfad, ausgabe] = process.argv.slice(2);
const daten = JSON.parse(fs.readFileSync(path.join(ausgabe, "daten.json"), "utf8"));

function pruefe(bedingung, text) {
  if (!bedingung) throw new Error("FEHLGESCHLAGEN: " + text);
  console.log("ok   " + text);
}

async function ausfuellen(page, d) {
  const felder = {
    "kaeuferreferenz": d.kaeuferreferenz,
    "verkaeufer.name": d.verkaeufer.name, "verkaeufer.strasse": d.verkaeufer.strasse,
    "verkaeufer.plz": d.verkaeufer.plz, "verkaeufer.ort": d.verkaeufer.ort,
    "verkaeufer.elektronische_adresse": d.verkaeufer.elektronische_adresse,
    "verkaeufer.kontakt.name": d.verkaeufer.kontakt.name, "verkaeufer.kontakt.telefon": d.verkaeufer.kontakt.telefon,
    "verkaeufer.kontakt.email": d.verkaeufer.kontakt.email,
    "kaeufer.name": d.kaeufer.name, "kaeufer.strasse": d.kaeufer.strasse, "kaeufer.plz": d.kaeufer.plz,
    "kaeufer.ort": d.kaeufer.ort, "kaeufer.elektronische_adresse": d.kaeufer.elektronische_adresse,
    "zahlung.kontoinhaber": d.zahlung.kontoinhaber,
  };
  for (const [pfad, wert] of Object.entries(felder)) await page.fill(`[data-pfad="${pfad}"]`, wert);
  for (let i = 0; i < d.positionen.length; i++) {
    if (i > 0) await page.click("#position-neu");
    const zeile = page.locator("#positionen tr").nth(i);
    const p = d.positionen[i];
    await zeile.locator('[data-feld="bezeichnung"]').fill(p.bezeichnung);
    await zeile.locator('[data-feld="menge"]').fill(p.menge);
    await zeile.locator('[data-feld="einheit"]').selectOption(p.einheit);
    await zeile.locator('[data-feld="einzelpreis"]').fill(p.einzelpreis.replace(".", ","));
    await zeile.locator('[data-feld="ust_satz"]').selectOption(p.ust_satz);
  }
}

async function einlesen(page, datei) {
  await page.goto(basis);
  await page.setInputFiles("#datei", datei);
  await page.waitForSelector("#schritt2:not([hidden])");
}

(async () => {
  const browser = await chromium.launch();
  // Optional für die öffentliche Variante hinter Caddy: E2E_BENUTZER / E2E_PASSWORT
  const login = process.env.E2E_BENUTZER
    ? { httpCredentials: { username: process.env.E2E_BENUTZER, password: process.env.E2E_PASSWORT || "" },
        ignoreHTTPSErrors: process.env.E2E_TLS_IGNORIEREN === "1" }
    : {};
  const context = await browser.newContext({ acceptDownloads: true, locale: "de-DE", ...login });
  const page = await context.newPage();
  const konsolenfehler = [];
  page.on("console", (m) => {
    // Erwartete Fehlerantworten der Negativtests (422) protokolliert Chromium ebenfalls.
    if (m.type() === "error" && !/status of 422/.test(m.text())) konsolenfehler.push(m.text());
  });
  page.on("pageerror", (e) => konsolenfehler.push(String(e)));

  // 1) Einlesen: Vorschläge übernommen und markiert
  await einlesen(page, pdfPfad);
  pruefe(await page.inputValue('[data-pfad="rechnungsnummer"]') === "RE-2026-0042", "Rechnungsnummer vorgeschlagen");
  pruefe(await page.inputValue('[data-pfad="summen_pdf.brutto"]') === "375.87", "Bruttosumme vorgeschlagen");
  pruefe(await page.locator('[data-pfad="zahlung.iban"].vorschlag').count() === 1, "Vorschlag ist markiert");
  pruefe(await page.inputValue('[data-pfad="kaeuferreferenz"]') === "", "Käuferreferenz bleibt leer (kein Platzhalter)");
  pruefe((await page.textContent("#pdftext")).includes("Gesamtbetrag"), "Extrahierter Text sichtbar");
  await page.screenshot({ path: path.join(ausgabe, "schritt2.png"), fullPage: true });

  // 2) Fehlende Pflichtfelder -> verständliche Meldung
  await page.click("#pruefen");
  await page.waitForSelector("#meldungen.fehler");
  const meldungstext = await page.textContent("#meldungen");
  pruefe(meldungstext.includes("Verkäufer: Name fehlt.") && meldungstext.includes("Käuferreferenz"),
    "Fehlende Pflichtfelder werden gemeldet");

  // 3) Falsche Summe -> Abbruch
  await ausfuellen(page, daten);
  await page.fill('[data-pfad="summen_pdf.brutto"]', "375,88");
  await page.click("#pruefen");
  await page.waitForFunction(() => document.querySelector("#meldungen").textContent.includes("weichen vom PDF ab"));
  pruefe((await page.textContent("#meldungen")).includes("Bruttosumme: berechnet 375,87 €, im PDF 375,88 €"),
    "Summenabweichung wird verständlich gemeldet");
  await page.fill('[data-pfad="summen_pdf.brutto"]', "375.87");

  // 4) Export je Format
  for (const [fmt, endung] of [["xrechnung", ".xml"], ["zugferd", ".pdf"], ["zip", ".zip"]]) {
    await page.check(`input[name="format"][value="${fmt}"]`);
    await page.click("#pruefen");
    await page.waitForSelector("#schritt3:not([hidden])");
    pruefe((await page.textContent("#summen")).includes("375,87"), `${fmt}: Summenübersicht`);
    pruefe(await page.isHidden("#sichtpruefung"), `${fmt}: keine Scan-Bestätigung bei Textschicht`);
    const [download] = await Promise.all([
      page.waitForEvent("download", { timeout: 240000 }),
      page.click("#herunterladen"),
    ]);
    const ziel = path.join(ausgabe, download.suggestedFilename());
    await download.saveAs(ziel);
    pruefe(ziel.endsWith(endung) && fs.statSync(ziel).size > 1000, `${fmt}: Download ${path.basename(ziel)}`);
    await page.waitForSelector("#meldungen.ok");
    const ok = await page.textContent("#meldungen");
    pruefe(ok.includes("gültig (Mustang)") && !ok.includes("nicht geprüft"), `${fmt}: Validierung bestanden`);
    if (fmt === "zip") await page.screenshot({ path: path.join(ausgabe, "schritt3.png"), fullPage: true });
    await page.click("#zurueck2");
  }

  // 5) Änderung nach Prüfung macht die Bestätigung ungültig
  await page.click("#pruefen");
  await page.waitForSelector("#schritt3:not([hidden])");
  await page.fill('[data-pfad="verkaeufer.name"]', daten.verkaeufer.name + " ");
  pruefe(await page.isHidden("#schritt3"), "Änderung nach Prüfung erfordert neue Bestätigung");

  // 6) Scan ohne Textschicht
  await einlesen(page, scanPfad);
  pruefe((await page.textContent("#meldungen")).includes("Keine Textschicht"), "Scan: Hinweis auf fehlende Textschicht");
  for (const [pfad, wert] of Object.entries({
    "rechnungsnummer": daten.rechnungsnummer, "rechnungsdatum": daten.rechnungsdatum,
    "faelligkeitsdatum": daten.faelligkeitsdatum, "verkaeufer.ust_id": daten.verkaeufer.ust_id,
    "zahlung.iban": daten.zahlung.iban, "summen_pdf.netto": "319,88", "summen_pdf.ust": "55,99",
    "summen_pdf.brutto": "375,87",
  })) await page.fill(`[data-pfad="${pfad}"]`, wert);
  await ausfuellen(page, daten);
  await page.check('input[name="format"][value="xrechnung"]');
  await page.click("#pruefen");
  await page.waitForSelector("#schritt3:not([hidden])");
  pruefe(await page.isVisible("#sichtpruefung"), "Scan: Bestätigung des Sichtabgleichs wird verlangt");
  await page.click("#herunterladen");
  await page.waitForFunction(() => document.querySelector("#meldungen").textContent.includes("keine Textschicht"));
  pruefe(true, "Scan: Export ohne Bestätigung abgelehnt");
  await page.check("#sichtpruefung");
  const [dl] = await Promise.all([page.waitForEvent("download", { timeout: 240000 }), page.click("#herunterladen")]);
  pruefe(dl.suggestedFilename() === "RE-2026-0042_xrechnung.xml", "Scan: Export nach Bestätigung");

  // 7) Keine Datei, die kein PDF ist
  await page.goto(basis);
  await page.setInputFiles("#datei", { name: "x.pdf", mimeType: "application/pdf", buffer: Buffer.from("kein pdf") });
  await page.waitForSelector("#meldungen.fehler");
  pruefe((await page.textContent("#meldungen")).includes("keine PDF-Datei"), "Nicht-PDF wird abgelehnt");

  pruefe(konsolenfehler.length === 0, "Keine Konsolen- oder CSP-Fehler" + (konsolenfehler.length ? ": " + konsolenfehler.join(" | ") : ""));
  await browser.close();
  console.log("Browser-Ablauf: alle Prüfungen bestanden.");
})().catch((e) => { console.error(e); process.exit(1); });
