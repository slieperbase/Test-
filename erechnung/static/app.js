"use strict";
(() => {
  const MAX_BYTES = 10 * 1024 * 1024;
  const $ = (sel) => document.querySelector(sel);
  const zustand = { datei: null, sha256: null, textschicht: true, pdfUrl: null, geprueft: false, status: null };

  function zeigeSchritt(n) {
    for (const i of [1, 2, 3]) {
      document.querySelector(`.schritte li[data-schritt="${i}"]`).classList.toggle("aktiv", i === n);
    }
    $("#schritt1").hidden = n !== 1;
    $("#schritt2").hidden = n === 1;
    $("#schritt3").hidden = n !== 3;
    if (n === 3) $("#schritt3").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function meldung(art, titel, liste) {
    const box = $("#meldungen");
    box.replaceChildren();
    if (!art) { box.hidden = true; return; }
    box.className = art;
    const p = document.createElement("strong");
    p.textContent = titel;
    box.append(p);
    if (liste && liste.length) {
      const ul = document.createElement("ul");
      for (const t of liste) { const li = document.createElement("li"); li.textContent = t; ul.append(li); }
      box.append(ul);
    }
    box.hidden = false;
    box.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  async function anfrage(url, body, istJson) {
    const headers = { "X-ERechnung": "1" };
    if (istJson) headers["Content-Type"] = "application/json";
    const antwort = await fetch(url, { method: "POST", body, headers, credentials: "same-origin" });
    return antwort;
  }

  async function fehlerAus(antwort) {
    try {
      const j = await antwort.json();
      return j.fehler || ["Unbekannter Fehler (" + antwort.status + ")."];
    } catch (_) {
      return ["Der Server antwortete mit Status " + antwort.status + "."];
    }
  }

  // ---------- Formular <-> JSON ----------
  function setzePfad(obj, pfad, wert) {
    const teile = pfad.split(".");
    let z = obj;
    for (const t of teile.slice(0, -1)) z = z[t] = z[t] || {};
    z[teile[teile.length - 1]] = wert;
  }
  function lesePfad(obj, pfad) {
    return pfad.split(".").reduce((o, t) => (o == null ? undefined : o[t]), obj);
  }

  function positionZeile(pos) {
    const tr = document.createElement("tr");
    const zelle = (el) => { const td = document.createElement("td"); td.append(el); tr.append(td); return el; };
    const eingabe = (feld, attrs) => {
      const i = document.createElement("input");
      i.dataset.feld = feld;
      Object.assign(i, attrs || {});
      i.value = pos[feld] || "";
      return zelle(i);
    };
    eingabe("bezeichnung", { ariaLabel: "Bezeichnung" });
    eingabe("menge", { inputMode: "decimal", ariaLabel: "Menge" });
    const einheit = document.createElement("select");
    einheit.dataset.feld = "einheit";
    einheit.ariaLabel = "Einheit";
    for (const [code, name] of Object.entries(zustand.status.einheiten)) {
      einheit.append(new Option(`${name} (${code})`, code));
    }
    einheit.value = pos.einheit || "H87";
    zelle(einheit);
    eingabe("einzelpreis", { inputMode: "decimal", ariaLabel: "Einzelpreis netto" });
    const satz = document.createElement("select");
    satz.dataset.feld = "ust_satz";
    satz.ariaLabel = "USt-Satz";
    satz.append(new Option("19 %", "19"), new Option("7 %", "7"));
    satz.value = pos.ust_satz || "19";
    zelle(satz);
    const weg = document.createElement("button");
    weg.type = "button";
    weg.className = "loeschen";
    weg.textContent = "Entfernen";
    weg.addEventListener("click", () => { tr.remove(); ungueltigMachen(); });
    zelle(weg);
    $("#positionen").append(tr);
  }

  function formularFuellen(daten, vorschlaege) {
    for (const el of document.querySelectorAll("[data-pfad]")) {
      const w = lesePfad(daten, el.dataset.pfad);
      if (w !== undefined && w !== null && w !== "") el.value = w;
      el.classList.toggle("vorschlag", Object.prototype.hasOwnProperty.call(vorschlaege, el.dataset.pfad));
      if (el.classList.contains("vorschlag")) el.title = "Aus dem PDF erkannt – bitte prüfen";
    }
    $("#positionen").replaceChildren();
    const pos = daten.positionen && daten.positionen.length ? daten.positionen : [zustand.status.leere_position];
    pos.forEach(positionZeile);
  }

  function formularLesen() {
    const daten = { waehrung: "EUR", positionen: [] };
    for (const el of document.querySelectorAll("[data-pfad]")) setzePfad(daten, el.dataset.pfad, el.value.trim());
    for (const tr of document.querySelectorAll("#positionen tr")) {
      const p = {};
      for (const el of tr.querySelectorAll("[data-feld]")) p[el.dataset.feld] = el.value.trim();
      if (Object.entries(p).some(([k, v]) => v && !["einheit", "ust_satz"].includes(k))) daten.positionen.push(p);
    }
    return daten;
  }

  function gewaehltesFormat() {
    return document.querySelector('input[name="format"]:checked').value;
  }

  function formatMarkieren() {
    const xr = gewaehltesFormat() !== "zugferd";
    for (const el of document.querySelectorAll(".nur-xr")) el.classList.toggle("optional", !xr);
  }

  function ungueltigMachen() {
    if (zustand.geprueft) { zustand.geprueft = false; zeigeSchritt(2); }
  }

  // ---------- Schritt 1: Einlesen ----------
  async function einlesen(datei) {
    meldung(null);
    if (!datei) return;
    if (datei.size > MAX_BYTES) { meldung("fehler", "Die Datei ist größer als 10 MiB."); return; }
    if (datei.type && datei.type !== "application/pdf") { meldung("fehler", "Bitte eine PDF-Datei wählen."); return; }
    $("#lesestatus").textContent = "PDF wird gelesen …";
    const fd = new FormData();
    fd.append("pdf", datei, "rechnung.pdf");
    let antwort;
    try { antwort = await anfrage("api/lesen", fd); }
    catch (_) { $("#lesestatus").textContent = ""; meldung("fehler", "Server nicht erreichbar."); return; }
    $("#lesestatus").textContent = "";
    if (!antwort.ok) { meldung("fehler", "Das PDF konnte nicht gelesen werden.", await fehlerAus(antwort)); return; }
    const e = await antwort.json();
    zustand.datei = datei;
    zustand.sha256 = e.sha256;
    zustand.textschicht = e.textschicht;
    if (zustand.pdfUrl) URL.revokeObjectURL(zustand.pdfUrl);
    zustand.pdfUrl = URL.createObjectURL(datei);
    $("#pdfansicht").src = zustand.pdfUrl;
    $("#pdftext").textContent = e.text || "(kein Text gefunden)";
    const ul = $("#hinweise");
    ul.replaceChildren();
    for (const h of e.hinweise) { const li = document.createElement("li"); li.textContent = h; ul.append(li); }
    formularFuellen(e.daten, e.vorschlaege);
    zustand.geprueft = false;
    zeigeSchritt(2);
    if (!e.textschicht) meldung("fehler", "Keine Textschicht gefunden (Scan?). Bitte alle Angaben manuell eintragen.");
  }

  // ---------- Schritt 2: Prüfen ----------
  function betrag(t) {
    return Number(t).toLocaleString("de-DE", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + " €";
  }

  async function pruefen(ev) {
    ev.preventDefault();
    meldung(null);
    const knopf = $("#pruefen");
    knopf.disabled = true;
    try {
      const daten = formularLesen();
      const antwort = await anfrage("api/pruefen", JSON.stringify({ daten, format: gewaehltesFormat() }), true);
      if (!antwort.ok) { meldung("fehler", "Bitte die Eingaben korrigieren:", await fehlerAus(antwort)); return; }
      const e = await antwort.json();
      const tb = $("#summen");
      tb.replaceChildren();
      const zeile = (titel, a, b) => {
        const tr = document.createElement("tr");
        for (const t of [titel, a, b]) { const td = document.createElement("td"); td.textContent = t; tr.append(td); }
        tb.append(tr);
      };
      for (const g of e.summen.steuer) zeile(`USt ${g.satz} % auf ${betrag(g.basis)}`, betrag(g.steuer), "");
      zeile("Netto", betrag(e.summen.netto), betrag(daten.summen_pdf.netto.replace(",", ".")));
      zeile("Umsatzsteuer", betrag(e.summen.ust), betrag(daten.summen_pdf.ust.replace(",", ".")));
      zeile("Brutto", betrag(e.summen.brutto), betrag(daten.summen_pdf.brutto.replace(",", ".")));
      const namen = { xrechnung: "XRechnung 3.0 (UBL-XML)", zugferd: "ZUGFeRD 2 / Factur-X EN 16931 (PDF)",
        zip: "XRechnung und ZUGFeRD als ZIP" };
      $("#formatanzeige").textContent = "Format: " + namen[gewaehltesFormat()];
      $("#sichtpruefung-zeile").hidden = zustand.textschicht;
      $("#sichtpruefung").checked = false;
      zustand.geprueft = true;
      zustand.daten = daten;
      meldung("ok", "Summen stimmen mit dem PDF überein.");
      zeigeSchritt(3);
    } catch (_) {
      meldung("fehler", "Server nicht erreichbar.");
    } finally {
      knopf.disabled = false;
    }
  }

  // ---------- Schritt 3: Export ----------
  async function herunterladen() {
    meldung(null);
    const knopf = $("#herunterladen");
    knopf.disabled = true;
    $("#exportstatus").textContent = "Datei wird erzeugt und geprüft – das kann einige Sekunden dauern …";
    try {
      const fd = new FormData();
      fd.append("pdf", zustand.datei, "rechnung.pdf");
      fd.append("sha256", zustand.sha256);
      fd.append("format", gewaehltesFormat());
      fd.append("daten", JSON.stringify(zustand.daten));
      if ($("#sichtpruefung").checked) fd.append("sichtpruefung_bestaetigt", "1");
      const antwort = await anfrage("api/export", fd);
      if (!antwort.ok) {
        $("#exportstatus").textContent = "";
        meldung("fehler", "Export abgebrochen:", await fehlerAus(antwort));
        return;
      }
      const blob = await antwort.blob();
      const cd = antwort.headers.get("Content-Disposition") || "";
      const name = (cd.match(/filename="([^"]+)"/) || [])[1] || "e-rechnung";
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = name;
      document.body.append(a);
      a.click();
      setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
      const pruefung = antwort.headers.get("X-ERechnung-Validierung") || "";
      $("#exportstatus").textContent = `Heruntergeladen: ${name}`;
      meldung("ok", `Datei „${name}“ erzeugt.`, pruefung ? ["Prüfung: " + pruefung] : []);
    } catch (_) {
      $("#exportstatus").textContent = "";
      meldung("fehler", "Server nicht erreichbar.");
    } finally {
      knopf.disabled = false;
    }
  }

  // ---------- Start ----------
  async function start() {
    try {
      const r = await fetch("api/status");
      zustand.status = await r.json();
    } catch (_) {
      meldung("fehler", "Server nicht erreichbar.");
      return;
    }
    $("#version").textContent = "Version " + zustand.status.version +
      (zustand.status.validierung_pflicht ? "" : " · Validierung ausgeschaltet (nur Entwicklung)");
    for (const sel of document.querySelectorAll("select.schemata")) {
      for (const [code, name] of Object.entries(zustand.status.adress_schemata)) sel.append(new Option(name, code));
      sel.value = "EM";
    }
    const eingabe = $("#datei");
    eingabe.addEventListener("change", () => einlesen(eingabe.files[0]));
    const ablage = $("#ablage");
    ablage.addEventListener("dragover", (e) => { e.preventDefault(); ablage.classList.add("ueber"); });
    ablage.addEventListener("dragleave", () => ablage.classList.remove("ueber"));
    ablage.addEventListener("drop", (e) => {
      e.preventDefault(); ablage.classList.remove("ueber");
      if (e.dataTransfer.files[0]) einlesen(e.dataTransfer.files[0]);
    });
    $("#formular").addEventListener("submit", pruefen);
    $("#formular").addEventListener("input", ungueltigMachen);
    $("#formular").addEventListener("change", (e) => { if (e.target.name === "format") formatMarkieren(); ungueltigMachen(); });
    $("#position-neu").addEventListener("click", () => { positionZeile(zustand.status.leere_position); ungueltigMachen(); });
    $("#zurueck1").addEventListener("click", () => { eingabe.value = ""; meldung(null); zeigeSchritt(1); });
    $("#zurueck2").addEventListener("click", () => { zustand.geprueft = false; zeigeSchritt(2); });
    $("#herunterladen").addEventListener("click", herunterladen);
    formatMarkieren();
  }
  start();
})();
