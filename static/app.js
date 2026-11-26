/* ================================================================
   Jarvis Cockpit – Logik im Browser
   - schickt deine Nachrichten an den Server (/api/chat)
   - Spracherkennung (Mikrofon -> Text)
   - Sprachausgabe (Text -> Stimme)
   - steuert die Balken-Animation
   ================================================================ */

// ---------- Elemente aus dem HTML holen ----------
const verlaufBox   = document.getElementById("verlauf");
const eingabeForm  = document.getElementById("eingabeForm");
const eingabeFeld  = document.getElementById("eingabeFeld");
const mikroKnopf   = document.getElementById("mikroKnopf");
const stimmeKnopf  = document.getElementById("stimmeKnopf");
const visualizer   = document.getElementById("visualizer");
const visLabel     = document.getElementById("visLabel");
const balkenReihe  = document.getElementById("balkenReihe");
const statusPunkt  = document.getElementById("statusPunkt");
const statusText   = document.getElementById("statusText");
const anzeigeModus = document.getElementById("anzeigeModus");
const anzeigeStimme = document.getElementById("anzeigeStimme");

// ---------- Zustand ----------
const verlauf = [];          // Gesprächsverlauf: [{rolle: "nutzer"|"jarvis", text: "..."}]
let stimmeAn = true;         // Sprachausgabe an/aus
let wartetAufAntwort = false;

// ---------- 1. Balken erzeugen ----------
const BALKEN_HOEHEN = [28, 48, 70, 45, 90, 62, 100, 76, 96, 52, 84, 58, 38, 24];
BALKEN_HOEHEN.forEach((hoehe, i) => {
  const balken = document.createElement("div");
  balken.className = "balken";
  balken.style.height = hoehe + "px";
  // Jeder Balken bekommt eine etwas andere Geschwindigkeit -> wirkt lebendig
  balken.style.animationDelay = (i % 5) * 0.12 + "s";
  balken.style.animationDuration = 0.7 + (i % 4) * 0.2 + "s";
  balkenReihe.appendChild(balken);
});

// ---------- 2. Modus anzeigen (Bereit / Hört / Denkt / Spricht) ----------
function setzeModus(modus) {
  visualizer.classList.remove("hoert", "denkt", "spricht");
  const texte = { bereit: "BEREIT", hoert: "ZUHÖREN", denkt: "DENKT", spricht: "SPRICHT" };
  const labels = { bereit: "SPRACHAUSGABE", hoert: "MIKROFON AKTIV", denkt: "VERARBEITE …", spricht: "SPRACHAUSGABE" };
  if (modus !== "bereit") visualizer.classList.add(modus);
  anzeigeModus.textContent = texte[modus];
  visLabel.textContent = labels[modus];
}

// ---------- 3. Nachrichten im Verlauf anzeigen ----------
function escapeHtml(text) {
  return text.replace(/[&<>"']/g, (z) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[z]));
}

// Einfache Formatierung: **fett**, Absätze, Aufzählungen
function formatiere(text) {
  return escapeHtml(text)
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .split(/\n{2,}/)
    .map((absatz) => "<p>" + absatz.replace(/^\s*[-*]\s+/gm, "• ").replace(/\n/g, "<br>") + "</p>")
    .join("");
}

function zeigeNachricht(rolle, text, quellen = [], istFehler = false) {
  const box = document.createElement("div");
  if (rolle === "nutzer") {
    box.className = "nachricht-nutzer";
    box.textContent = text;
  } else {
    box.className = "nachricht-jarvis" + (istFehler ? " nachricht-fehler" : "");
    box.innerHTML = formatiere(text);
    if (quellen.length) {
      const liste = document.createElement("div");
      liste.className = "quellen";
      quellen.forEach((q) => {
        const link = document.createElement("a");
        link.href = q.link;
        link.target = "_blank";
        link.rel = "noopener";
        link.textContent = q.titel;
        liste.appendChild(link);
      });
      box.appendChild(liste);
    }
  }
  verlaufBox.appendChild(box);
  verlaufBox.scrollTop = verlaufBox.scrollHeight;
}

// ---------- 4. Nachricht an Jarvis schicken ----------
function kurzerHinweis(text) {
  visLabel.textContent = text;
  visualizer.classList.add("denkt");
}

async function sendeAnJarvis(text) {
  text = text.trim();
  if (!text) return;
  if (wartetAufAntwort) { kurzerHinweis("BIN NOCH DRAN – EINEN MOMENT …"); return; }

  stopSprechen();
  zeigeNachricht("nutzer", text);
  verlauf.push({ rolle: "nutzer", text });
  eingabeFeld.value = "";
  wartetAufAntwort = true;
  setzeModus("denkt");

  // Zwischenstände anzeigen, damit man sieht, dass er arbeitet
  const t1 = setTimeout(() => kurzerHinweis("SERVER WACHT AUF / GOOGLE AUSGELASTET …"), 8000);
  const t2 = setTimeout(() => kurzerHinweis("DAUERT LÄNGER – BLEIB DRAN …"), 30000);
  const abbruch = new AbortController();
  const t3 = setTimeout(() => abbruch.abort(), 150000);

  try {
    const antwort = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ verlauf }),
      signal: abbruch.signal,
    });
    if (antwort.status === 401) { location.href = "/login"; return; }
    const daten = await antwort.json();

    if (!antwort.ok) throw new Error(daten.fehler || "Unbekannter Fehler");

    document.getElementById("anzeigeWeb").textContent = daten.web === false ? "AUS" : "AKTIV";
    verlauf.push({ rolle: "jarvis", text: daten.antwort });
    zeigeNachricht("jarvis", daten.antwort, daten.quellen || []);
    sprich(daten.antwort);
  } catch (fehler) {
    verlauf.pop(); // fehlgeschlagene Frage nicht im Verlauf behalten
    const meldung = fehler.name === "AbortError"
      ? "Keine Antwort nach 2,5 Minuten. Versuch es bitte nochmal."
      : "Störung im System: " + fehler.message;
    zeigeNachricht("jarvis", meldung, [], true);
    setzeModus("bereit");
  } finally {
    clearTimeout(t1); clearTimeout(t2); clearTimeout(t3);
    wartetAufAntwort = false;
  }
}

eingabeForm.addEventListener("submit", (e) => {
  e.preventDefault();
  sendeAnJarvis(eingabeFeld.value);
});

// Schnellknöpfe
document.querySelectorAll(".schnell button[data-befehl]").forEach((knopf) => {
  knopf.addEventListener("click", () => sendeAnJarvis(knopf.dataset.befehl));
});
document.querySelectorAll(".schnell button[data-vorlage]").forEach((knopf) => {
  knopf.addEventListener("click", () => {
    eingabeFeld.value = knopf.dataset.vorlage;
    eingabeFeld.focus();
  });
});

// ---------- 5. Sprachausgabe (Text -> Stimme) ----------
// Zwei Wege:
//   A) KI-Stimme "Thorsten" (Piper, läuft lokal auf dem Mac) + Sci-Fi-Effekt  <- Standard
//   B) Mac-Stimme des Browsers                                                <- Notlösung
const stimmeAuswahl    = document.getElementById("stimmeAuswahl");
const engineAuswahl    = document.getElementById("engineAuswahl");
const macStimmeBereich = document.getElementById("macStimmeBereich");
const serverStimmeBereich = document.getElementById("serverStimmeBereich");
const serverStimmeAuswahl = document.getElementById("serverStimmeAuswahl");
let serverStimmen = { gemini: {}, edge: {} };   // kommt vom Server
const tempoRegler      = document.getElementById("tempoRegler");
const hoeheRegler      = document.getElementById("hoeheRegler");
const effektRegler     = document.getElementById("effektRegler");
const tempoWert        = document.getElementById("tempoWert");
const hoeheWert        = document.getElementById("hoeheWert");
const effektWert       = document.getElementById("effektWert");
const stimmePanel      = document.getElementById("stimmePanel");
const stimmeMenueKnopf = document.getElementById("stimmeMenueKnopf");

let kiStimmeVerfuegbar = false;   // wird beim Start vom Server gemeldet

// ----- Einstellungen merken -----
function ladeEinstellungen() {
  try { return JSON.parse(localStorage.getItem("jarvisStimme3")) || {}; } catch { return {}; }
}
function speichereEinstellungen() {
  try {
    const s = ladeEinstellungen();
    s.serverStimme = s.serverStimme || {};
    if (serverStimmeAuswahl.value) s.serverStimme[engineAuswahl.value] = serverStimmeAuswahl.value;
    localStorage.setItem("jarvisStimme3", JSON.stringify({
      engine: engineAuswahl.value, name: stimmeAuswahl.value, serverStimme: s.serverStimme,
      tempo: tempoRegler.value, hoehe: hoeheRegler.value, effekt: effektRegler.value,
    }));
  } catch { /* nicht schlimm */ }
}
const gespeichert = ladeEinstellungen();
tempoRegler.value  = gespeichert.tempo  || "1";
hoeheRegler.value  = gespeichert.hoehe  || "1";
effektRegler.value = gespeichert.effekt || "0.2";   // leichter Cockpit-Klang, Stimme bleibt natürlich
engineAuswahl.value = gespeichert.engine || "gemini";

// Stimmen-Liste passend zur Stimm-Art füllen (Google- bzw. Microsoft-Stimmen)
function fuelleServerStimmen() {
  const liste = serverStimmen[engineAuswahl.value] || {};
  serverStimmeAuswahl.innerHTML = "";
  Object.entries(liste).forEach(([name, beschreibung]) => {
    const option = document.createElement("option");
    option.value = name;
    option.textContent = engineAuswahl.value === "edge" ? beschreibung : `${name} – ${beschreibung}`;
    serverStimmeAuswahl.appendChild(option);
  });
  const wunsch = (ladeEinstellungen().serverStimme || {})[engineAuswahl.value];
  if (wunsch && liste[wunsch]) serverStimmeAuswahl.value = wunsch;
}

function zeigeWerte() {
  tempoWert.textContent  = Number(tempoRegler.value).toFixed(2);
  hoeheWert.textContent  = Number(hoeheRegler.value).toFixed(2);
  effektWert.textContent = Math.round(effektRegler.value * 100) + "%";
  macStimmeBereich.hidden = engineAuswahl.value !== "mac";
  serverStimmeBereich.hidden = !["gemini", "edge"].includes(engineAuswahl.value);
  stelleEffektEin();
}

function nutzeKiStimme() {
  // Server-Stimme: Google/Microsoft immer, Thorsten nur wenn auf dem Mac installiert
  return ["gemini", "edge"].includes(engineAuswahl.value) || (engineAuswahl.value === "ki" && kiStimmeVerfuegbar);
}

// ----- Web-Audio: Sci-Fi-Effektkette + Analyse für die Balken -----
let audio = null;      // AudioContext und Effekt-Knoten
let aktuelleQuelle = null;
let sprechNummer = 0;  // zum Abbrechen: jede neue Ausgabe bekommt eine neue Nummer

function baueAudio() {
  if (audio) return audio;
  const ctx = new (window.AudioContext || window.webkitAudioContext)();

  const eingang  = ctx.createGain();
  // 1. Tiefen weg, Präsenz hoch -> "Funk/Lautsprecher"-Charakter
  const hochpass = ctx.createBiquadFilter(); hochpass.type = "highpass"; hochpass.frequency.value = 140;
  const praesenz = ctx.createBiquadFilter(); praesenz.type = "peaking"; praesenz.frequency.value = 2600; praesenz.Q.value = 0.9;

  // 2. Ringmodulator (leicht) -> metallisch-robotisch
  const ringGain = ctx.createGain();
  const ringOsz  = ctx.createOscillator(); ringOsz.frequency.value = 55;
  const ringTiefe = ctx.createGain();
  ringOsz.connect(ringTiefe); ringTiefe.connect(ringGain.gain); ringOsz.start();

  // 3. Kammfilter (sehr kurzes Echo mit Rückkopplung) -> "Blech"-Resonanz
  const kammDelay = ctx.createDelay(0.05); kammDelay.delayTime.value = 0.0085;
  const kammRueck = ctx.createGain();
  const kammMix   = ctx.createGain();
  kammDelay.connect(kammRueck); kammRueck.connect(kammDelay); kammDelay.connect(kammMix);

  // 4. Kurzer Hall -> Raum/Cockpit
  const hall = ctx.createConvolver(); hall.buffer = erzeugeHall(ctx, 0.9);
  const hallMix = ctx.createGain();

  // 5. Kompressor + Analyse
  const kompressor = ctx.createDynamicsCompressor();
  kompressor.threshold.value = -20; kompressor.ratio.value = 4;
  const analyse = ctx.createAnalyser(); analyse.fftSize = 64; analyse.smoothingTimeConstant = 0.6;

  // Verkabelung
  eingang.connect(hochpass); hochpass.connect(praesenz); praesenz.connect(ringGain);
  ringGain.connect(kompressor);              // trockenes Signal
  ringGain.connect(kammDelay); kammMix.connect(kompressor);
  ringGain.connect(hall); hall.connect(hallMix); hallMix.connect(kompressor);
  kompressor.connect(analyse); analyse.connect(ctx.destination);

  audio = { ctx, eingang, praesenz, ringGain, ringTiefe, kammRueck, kammMix, hallMix, analyse };
  stelleEffektEin();
  return audio;
}

// Handy-Browser erlauben Ton erst nach einer Berührung -> Audio beim ersten Tippen freischalten
document.addEventListener("pointerdown", () => {
  const a = baueAudio();
  if (a.ctx.state === "suspended") a.ctx.resume();
});

function erzeugeHall(ctx, sekunden) {
  // Künstlicher Hall: abklingendes Rauschen
  const laenge = Math.floor(ctx.sampleRate * sekunden);
  const puffer = ctx.createBuffer(2, laenge, ctx.sampleRate);
  for (let kanal = 0; kanal < 2; kanal++) {
    const daten = puffer.getChannelData(kanal);
    for (let i = 0; i < laenge; i++) daten[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / laenge, 3);
  }
  return puffer;
}

function stelleEffektEin() {
  if (!audio) return;
  const s = Number(effektRegler.value);     // 0 = sauber, 1 = volle Maschine
  audio.praesenz.gain.value  = 6 * s;
  audio.ringGain.gain.value  = 1 - 0.18 * s; // Grundpegel
  audio.ringTiefe.gain.value = 0.18 * s;     // Modulationstiefe
  audio.kammRueck.gain.value = 0.45 * s;
  audio.kammMix.gain.value   = 0.55 * s;
  audio.hallMix.gain.value   = 0.22 * s;
}

// ----- Balken live im Takt der Stimme -----
const alleBalken = () => balkenReihe.querySelectorAll(".balken");
function animiereBalken(nummer) {
  if (!audio || nummer !== sprechNummer) return;
  const werte = new Uint8Array(audio.analyse.frequencyBinCount);
  audio.analyse.getByteFrequencyData(werte);
  const balken = alleBalken();
  balken.forEach((b, i) => {
    // Mitte = Sprachfrequenzen, außen leiser -> symmetrisches Bild
    const index = 2 + Math.abs(i - (balken.length - 1) / 2) * 1.6;
    const wert = werte[Math.min(werte.length - 1, Math.round(index))] / 255;
    b.style.transform = `scaleY(${Math.max(0.08, wert * 1.15)})`;
  });
  requestAnimationFrame(() => animiereBalken(nummer));
}
function balkenZuruecksetzen() {
  visualizer.classList.remove("live");
  alleBalken().forEach((b) => (b.style.transform = ""));
}

// ----- Text in Sätze teilen (dann kann er schon reden, während der Rest noch erzeugt wird) -----
function teileInStuecke(text) {
  // Google-Stimme: nur 2 Anfragen pro Antwort (schont das Tageslimit) – erster Satz sofort, Rest am Stück
  if (engineAuswahl.value === "gemini") {
    const erster = (text.match(/^[^.!?]+[.!?]+\s*/) || [text])[0];
    const rest = text.slice(erster.length).trim();
    return rest ? [erster.trim(), rest] : [erster.trim()];
  }
  const saetze = text.match(/[^.!?]+[.!?]*\s*/g) || [text];
  const stuecke = [];
  let aktuell = "";
  for (const satz of saetze) {
    if ((aktuell + satz).length > 220 && aktuell) { stuecke.push(aktuell.trim()); aktuell = ""; }
    aktuell += satz;
  }
  if (aktuell.trim()) stuecke.push(aktuell.trim());
  return stuecke;
}

async function holeAudio(text) {
  const tempo = Number(tempoRegler.value);
  const hoehe = Number(hoeheRegler.value);
  // Tonhöhe ändern wir über die Abspielgeschwindigkeit; das Tempo gleichen wir beim Erzeugen aus
  const antwort = await fetch("/api/sprich", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      text,
      engine: engineAuswahl.value === "ki" ? "piper" : engineAuswahl.value,
      stimme: serverStimmeAuswahl.value,
      laenge: hoehe / tempo,     // Thorsten
      tempo: tempo / hoehe,      // Microsoft (Tonhöhe ändert beim Abspielen auch das Tempo)
    }),
  });
  if (!antwort.ok) throw new Error("KI-Stimme nicht verfügbar");
  const roh = await antwort.arrayBuffer();
  return audio.ctx.decodeAudioData(roh);
}

async function sprichKi(text, nummer) {
  const a = baueAudio();
  if (a.ctx.state === "suspended") await a.ctx.resume();
  const stuecke = teileInStuecke(text);
  const ladeVorgaenge = stuecke.map((s) => holeAudio(s));  // alle gleichzeitig anfordern

  for (let i = 0; i < stuecke.length; i++) {
    const puffer = await ladeVorgaenge[i];
    if (nummer !== sprechNummer) return;          // abgebrochen
    await new Promise((fertig) => {
      const quelle = a.ctx.createBufferSource();
      quelle.buffer = puffer;
      quelle.playbackRate.value = Number(hoeheRegler.value);
      quelle.connect(a.eingang);
      quelle.onended = fertig;
      aktuelleQuelle = quelle;
      if (i === 0) {
        setzeModus("spricht");
        visualizer.classList.add("live");
        animiereBalken(nummer);
      }
      quelle.start();
    });
  }
}

// ----- Geräte-Stimme (Notlösung: Mac bzw. Android) -----
function fuelleStimmenListe() {
  const stimmen = speechSynthesis.getVoices().filter((s) => s.lang.toLowerCase().startsWith("de"));
  if (!stimmen.length) return;
  stimmeAuswahl.innerHTML = "";
  stimmen.forEach((s) => {
    const option = document.createElement("option");
    option.value = s.name;
    option.textContent = s.name;
    stimmeAuswahl.appendChild(option);
  });
  const wunsch = gespeichert.name && stimmen.find((s) => s.name === gespeichert.name);
  stimmeAuswahl.value = wunsch ? wunsch.name : stimmen[0].name;
}
if ("speechSynthesis" in window) {
  fuelleStimmenListe();
  speechSynthesis.onvoiceschanged = fuelleStimmenListe;
}

function sprichMac(text) {
  if (!("speechSynthesis" in window)) { setzeModus("bereit"); return; }
  const satz = new SpeechSynthesisUtterance(text);
  satz.lang = "de-DE";
  const stimme = speechSynthesis.getVoices().find((s) => s.name === stimmeAuswahl.value);
  if (stimme) satz.voice = stimme;
  satz.rate = Number(tempoRegler.value);
  satz.pitch = Number(hoeheRegler.value);
  satz.onstart = () => setzeModus("spricht");
  satz.onend = () => setzeModus("bereit");
  satz.onerror = () => setzeModus("bereit");
  speechSynthesis.speak(satz);
}

// ----- Gemeinsamer Einstieg -----
function fuerSprache(text) {
  // Formatierungszeichen entfernen, damit sie nicht mitgesprochen werden
  return text.replace(/\*\*/g, "").replace(/[#*_`>]/g, "").replace(/\s+/g, " ").trim();
}

async function sprich(text, auchWennAus = false) {
  if (!stimmeAn && !auchWennAus) { setzeModus("bereit"); return; }
  const sauber = fuerSprache(text);
  const nummer = ++sprechNummer;

  if (nutzeKiStimme()) {
    try {
      await sprichKi(sauber, nummer);
    } catch (fehler) {
      console.warn("KI-Stimme fehlgeschlagen, nutze Mac-Stimme:", fehler);
      if (nummer === sprechNummer) sprichMac(sauber);
      return;
    }
    if (nummer === sprechNummer) { balkenZuruecksetzen(); setzeModus("bereit"); }
  } else {
    sprichMac(sauber);
  }
}

function stopSprechen() {
  sprechNummer++;
  if (aktuelleQuelle) { try { aktuelleQuelle.stop(); } catch { /* schon gestoppt */ } aktuelleQuelle = null; }
  if ("speechSynthesis" in window) speechSynthesis.cancel();
  balkenZuruecksetzen();
}

// ----- Menü bedienen -----
stimmeMenueKnopf.addEventListener("click", () => {
  stimmePanel.hidden = !stimmePanel.hidden;
  stimmeMenueKnopf.setAttribute("aria-expanded", String(!stimmePanel.hidden));
});
document.getElementById("stimmePanelZu").addEventListener("click", () => {
  stimmePanel.hidden = true;
  stimmeMenueKnopf.setAttribute("aria-expanded", "false");
});
document.getElementById("stimmeTesten").addEventListener("click", () => {
  stopSprechen();
  sprich("Guten Tag. Alle Systeme laufen. Ich bin bereit, wenn du es bist.", true);
});
[tempoRegler, hoeheRegler, effektRegler].forEach((regler) =>
  regler.addEventListener("input", () => { zeigeWerte(); speichereEinstellungen(); }));
[stimmeAuswahl, serverStimmeAuswahl].forEach((feld) =>
  feld.addEventListener("change", () => { zeigeWerte(); speichereEinstellungen(); }));
engineAuswahl.addEventListener("change", () => { fuelleServerStimmen(); zeigeWerte(); speichereEinstellungen(); });
zeigeWerte();

stimmeKnopf.addEventListener("click", () => {
  stimmeAn = !stimmeAn;
  if (!stimmeAn) stopSprechen();
  anzeigeStimme.textContent = stimmeAn ? "AN" : "AUS";
  stimmeKnopf.classList.toggle("aus", !stimmeAn);
});

// ---------- 6. Spracherkennung (Mikrofon -> Text) ----------
const Erkennung = window.SpeechRecognition || window.webkitSpeechRecognition;
let erkennung = null;
let hoertZu = false;

if (Erkennung) {
  erkennung = new Erkennung();
  erkennung.lang = "de-DE";
  erkennung.interimResults = true;   // Text schon während des Sprechens zeigen
  erkennung.continuous = false;      // stoppt automatisch nach einer Pause

  erkennung.onresult = (ereignis) => {
    let text = "";
    let fertig = false;
    for (const ergebnis of ereignis.results) {
      text += ergebnis[0].transcript;
      if (ergebnis.isFinal) fertig = true;
    }
    eingabeFeld.value = text;
    // Android beendet die Erkennung manchmal nicht von selbst -> bei fertigem Satz selbst stoppen
    if (fertig) erkennung.stop();
  };

  erkennung.onend = () => {
    hoertZu = false;
    mikroKnopf.classList.remove("aktiv");
    if (eingabeFeld.value.trim()) {
      sendeAnJarvis(eingabeFeld.value);
    } else {
      setzeModus("bereit");
    }
  };

  erkennung.onerror = (ereignis) => {
    const texte = {
      "not-allowed": "Ich habe keinen Zugriff aufs Mikrofon. Erlaube es in den Browser- bzw. App-Einstellungen.",
      "service-not-allowed": "Spracherkennung ist hier gesperrt. Öffne Jarvis in Chrome.",
      "no-speech": "Ich habe nichts gehört. Drück nochmal und sprich direkt los.",
      "audio-capture": "Kein Mikrofon gefunden.",
      "network": "Spracherkennung braucht Internet – Verbindung prüfen.",
    };
    if (texte[ereignis.error]) zeigeNachricht("jarvis", texte[ereignis.error], [], true);
  };
} else {
  mikroKnopf.disabled = true;
  mikroKnopf.title = "Spracherkennung wird in diesem Browser nicht unterstützt – bitte Chrome verwenden.";
}

mikroKnopf.addEventListener("click", () => {
  if (!erkennung) return;
  if (hoertZu) {
    erkennung.stop();
    return;
  }
  stopSprechen();
  eingabeFeld.value = "";
  hoertZu = true;
  mikroKnopf.classList.add("aktiv");
  setzeModus("hoert");
  erkennung.start();
});

// ---------- 7. Weltkarte mit Brennpunkten ----------
const karteStatus = document.getElementById("karteStatus");
let karte = null;
let punkteEbene = null;

function baueKarte() {
  if (karte || !window.L) return;
  karte = L.map("karte", {
    zoomControl: false, worldCopyJump: true, minZoom: 1, maxZoom: 5,
    scrollWheelZoom: false, attributionControl: true,
  }).setView([28, 20], 1);
  // Eigene Weltkarte (Natural Earth, liegt im Projekt) – kein Kartenanbieter, kein Schlüssel nötig
  fetch("/welt.geo.json")
    .then((antwort) => antwort.json())
    .then((welt) => {
      L.geoJSON(welt, {
        interactive: false,
        style: { color: "#6b1d17", weight: 0.6, fillColor: "#1c0705", fillOpacity: 1 },
      }).addTo(karte).bringToBack();
    })
    .catch(() => { karteStatus.textContent = "KARTE FEHLT"; });
  karte.attributionControl.setPrefix(false).addAttribution("Natural Earth");
  punkteEbene = L.layerGroup().addTo(karte);
}

async function ladeLage() {
  baueKarte();
  if (!karte) { karteStatus.textContent = "KARTE NICHT GELADEN"; return; }
  try {
    const antwort = await fetch("/api/lage");
    if (antwort.status === 401) return;
    const daten = await antwort.json();
    const punkte = daten.brennpunkte || [];
    punkteEbene.clearLayers();
    const maximum = Math.max(1, ...punkte.map((p) => p.anzahl));
    punkte.forEach((p) => {
      const staerke = p.anzahl / maximum;   // 0..1 -> Größe und Helligkeit
      const punkt = L.circleMarker([p.lat, p.lon], {
        radius: 3 + staerke * 9, color: "#ff3b2f", weight: 1,
        fillColor: "#ff3b2f", fillOpacity: 0.3 + 0.5 * staerke,
        className: "brennpunkt" + (staerke > 0.55 ? " heiss" : ""),
      });
      punkt.bindTooltip(`${p.land} · ${p.anzahl} Meldungen · ${p.quellen.length} Quellen`, { direction: "top" });
      punkt.on("click", () =>
        sendeAnJarvis(`Weltlage: Was ist gerade in ${p.land} los? Vergleiche kritisch, wie die verschiedenen Quellen darüber berichten.`));
      punkteEbene.addLayer(punkt);
    });
    karteStatus.textContent = punkte.length ? `${punkte.length} BRENNPUNKTE` : "KEINE DATEN";
  } catch {
    karteStatus.textContent = "OFFLINE";
  }
}
setInterval(ladeLage, 15 * 60 * 1000);   // alle 15 Minuten auffrischen

// ---------- 8. Beim Start prüfen, ob der Server bereit ist ----------
async function pruefeStatus() {
  try {
    const antwort = await fetch("/api/status");
    if (antwort.status === 401) { location.href = "/login"; return; }
    const daten = await antwort.json();
    kiStimmeVerfuegbar = Boolean(daten.ki_stimme);
    if (!kiStimmeVerfuegbar) engineAuswahl.querySelector('option[value="ki"]').textContent = "Thorsten (hier nicht installiert)";
    if (daten.stimmen) { serverStimmen = daten.stimmen; fuelleServerStimmen(); }
    if (daten.bereit) {
      statusPunkt.classList.add("an");
      statusText.textContent = "ONLINE";
      zeigeNachricht("jarvis", "Systeme hochgefahren. Ich bin da. Drück das Mikrofon oder schreib mir. Tipp auf einen roten Punkt der Karte, dann erkläre ich dir die Lage dort.");
      ladeLage();
    } else {
      statusText.textContent = "KEIN SCHLÜSSEL";
      zeigeNachricht("jarvis", "Mir fehlt der API-Schlüssel. Trag ihn in die Datei .env ein und starte mich neu.", [], true);
    }
  } catch {
    statusText.textContent = "OFFLINE";
    zeigeNachricht("jarvis", "Keine Verbindung zum Server. Läuft das Startprogramm noch?", [], true);
  }
}

setzeModus("bereit");
pruefeStatus();
