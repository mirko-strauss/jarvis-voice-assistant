"""
Jarvis – dein persönlicher Assistent
Meilenstein 1: Server, der zwischen deinem Interface (Browser) und Gemini vermittelt.

Ablauf:
  Browser  --(deine Frage)-->  dieser Flask-Server  --(Frage + Anleitung)-->  Gemini
  Browser  <--(Antwort)------  dieser Flask-Server  <--(Antwort + Quellen)--  Gemini

Der API-Schlüssel bleibt hier auf dem Server (in der Datei .env) und kommt nie in den Browser.
"""

import hmac
import io
import os
import secrets
import threading
import time
import wave
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from flask import Flask, Response, jsonify, redirect, request, send_from_directory, session
from google import genai
from google.genai import types

from werkzeug.middleware.proxy_fix import ProxyFix

from nachrichten import aktuelle_meldungen, braucht_nachrichten, brennpunkte
from sicherheit import MAX_NACHRICHTEN, SICHERHEITS_HEADER, RateLimiter, verlauf_pruefen
from werkzeuge import ALLE_WERKZEUGE
import stimme as stimm_modul

# ---------------------------------------------------------------------------
# 1. Einstellungen laden
# ---------------------------------------------------------------------------
PROJEKT_ORDNER = Path(__file__).parent
load_dotenv(PROJEKT_ORDNER / ".env")

API_SCHLUESSEL = os.getenv("GEMINI_API_KEY", "").strip()
MODELL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
# Ersatzmodelle, falls das Hauptmodell überlastet ist (kommagetrennt in .env änderbar)
ERSATZ_MODELLE = [m.strip() for m in os.getenv("GEMINI_ERSATZ", "gemini-3.6-flash").split(",") if m.strip()]
ZEITZONE = ZoneInfo("Europe/Berlin")

# Jarvis' Persönlichkeit steht in einer eigenen Textdatei – so kannst du sie
# ändern, ohne den Code anzufassen.
ANLEITUNG = (PROJEKT_ORDNER / "jarvis_anleitung.txt").read_text(encoding="utf-8")

# Wie viele frühere Nachrichten Jarvis sich pro Anfrage merkt
MAX_VERLAUF = 20

app = Flask(__name__, static_folder="static", static_url_path="")
if os.getenv("RENDER"):
    # Hinter dem Render-Proxy: echte Besucher-IP und HTTPS korrekt erkennen
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

# Rate-Limits pro IP-Adresse: schützt vor Passwort-Raten und vor Missbrauch des API-Budgets
LOGIN_LIMIT = RateLimiter(max_anfragen=5, fenster_sek=15 * 60)   # 5 Fehlversuche pro 15 Minuten
CHAT_LIMIT = RateLimiter(max_anfragen=20, fenster_sek=60)        # 20 Fragen pro Minute
SPRICH_LIMIT = RateLimiter(max_anfragen=40, fenster_sek=60)      # 40 Sprachausgaben pro Minute


def besucher_ip() -> str:
    return request.remote_addr or "unbekannt"

# ---------------------------------------------------------------------------
# Passwortschutz – nur aktiv, wenn JARVIS_PASSWORT gesetzt ist (im Internet: Pflicht!)
# ---------------------------------------------------------------------------
PASSWORT = os.getenv("JARVIS_PASSWORT", "").strip()
app.secret_key = os.getenv("SECRET_KEY") or secrets.token_hex(32)
app.permanent_session_lifetime = timedelta(days=365)   # einmal anmelden, 1 Jahr gültig
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  SESSION_COOKIE_SECURE=bool(os.getenv("RENDER")))  # auf Render nur über HTTPS
OFFENE_PFADE = {"/login", "/manifest.webmanifest", "/icon-192.png", "/icon-512.png", "/apple-touch-icon.png"}

# ---------------------------------------------------------------------------
# KI-Stimme (Piper) – läuft komplett auf deinem Mac, kostenlos und unbegrenzt
# ---------------------------------------------------------------------------
STIMM_DATEI = PROJEKT_ORDNER / "stimmen" / "de_DE-thorsten-high.onnx"
piper_stimme = None
piper_sperre = threading.Lock()  # Piper soll immer nur einen Satz gleichzeitig erzeugen


def lade_piper_stimme():
    """Lädt die Thorsten-Stimme einmal beim Start. Klappt das nicht, nutzt das Interface die Geräte-Stimme."""
    global piper_stimme
    if not STIMM_DATEI.exists():
        print("  [Stimme] Keine KI-Stimme gefunden – Jarvis nutzt die Geräte-Stimme.")
        return
    try:
        from piper import PiperVoice
        piper_stimme = PiperVoice.load(str(STIMM_DATEI))
        print("  [Stimme] KI-Stimme 'Thorsten' geladen.")
    except Exception as fehler:
        print(f"  [Stimme] KI-Stimme konnte nicht geladen werden ({fehler}) – Jarvis nutzt die Geräte-Stimme.")

lade_piper_stimme()

# Der Gemini-Client wird nur erstellt, wenn ein Schlüssel da ist
# timeout in Millisekunden: lange Antworten brauchen im Gratis-Tarif Zeit -> 45 s pro Versuch
gemini = (genai.Client(api_key=API_SCHLUESSEL, http_options=types.HttpOptions(timeout=45_000))
          if API_SCHLUESSEL else None)

# Budget-Sperre: GEMINI_API_KEY = bezahltes Projekt (schnell, mit Monatslimit bei Google).
# Ist das Monatsbudget/Guthaben aufgebraucht, schaltet Jarvis auf GEMINI_API_KEY_FREI um
# (Schlüssel aus einem zweiten Projekt OHNE Abrechnung = kostenlose Stufe). Es wird nie mehr abgebucht.
FREI_SCHLUESSEL = os.getenv("GEMINI_API_KEY_FREI", "").strip()
gemini_frei = (genai.Client(api_key=FREI_SCHLUESSEL, http_options=types.HttpOptions(timeout=45_000))
               if FREI_SCHLUESSEL else None)
bezahlt_pausiert_bis = 0.0


def aktiver_client():
    """Bezahlter Schlüssel, außer das Budget ist gerade aufgebraucht."""
    if gemini_frei is not None and time.time() < bezahlt_pausiert_bis:
        return gemini_frei
    return gemini


def ist_budget_ende(fehler) -> bool:
    text = str(fehler).lower()
    return any(w in text for w in ("spending cap", "spend cap", "credits are depleted", "prepayment",
                                   "billing account", "insufficient balance"))


def budget_sperren():
    """Bezahlten Schlüssel für 6 Stunden ruhen lassen (danach kurzer neuer Versuch)."""
    global bezahlt_pausiert_bis
    bezahlt_pausiert_bis = time.time() + 6 * 3600
    print("[Budget] Monatsbudget/Guthaben erreicht – Jarvis nutzt jetzt die kostenlose Stufe.", flush=True)


# ---------------------------------------------------------------------------
# 2. Hilfsfunktionen
# ---------------------------------------------------------------------------
def anleitung_mit_datum() -> str:
    """Hängt Datum und Uhrzeit an, damit Jarvis weiß, welcher Tag heute ist."""
    jetzt = datetime.now(ZEITZONE)
    wochentage = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
    zeitangabe = f"{wochentage[jetzt.weekday()]}, {jetzt:%d.%m.%Y}, {jetzt:%H:%M} Uhr (Europe/Berlin)"
    return f"{ANLEITUNG}\n\nAKTUELLES DATUM UND UHRZEIT: {zeitangabe}"


def verlauf_zu_gemini(verlauf: list) -> list:
    """Wandelt den Gesprächsverlauf aus dem Browser in das Format von Gemini um."""
    inhalte = []
    for eintrag in verlauf[-MAX_VERLAUF:]:
        rolle = "user" if eintrag.get("rolle") == "nutzer" else "model"
        text = str(eintrag.get("text", "")).strip()
        if text:
            inhalte.append(types.Content(role=rolle, parts=[types.Part(text=text)]))
    return inhalte


def quellen_auslesen(antwort) -> list:
    """Holt die Webseiten heraus, die Gemini bei der Websuche benutzt hat."""
    quellen = []
    try:
        metadaten = antwort.candidates[0].grounding_metadata
        for stueck in (metadaten.grounding_chunks or []):
            if stueck.web and stueck.web.uri:
                quellen.append({"titel": stueck.web.title or stueck.web.uri, "link": stueck.web.uri})
    except (AttributeError, IndexError, TypeError):
        pass  # Keine Websuche benutzt -> keine Quellen
    # Doppelte entfernen, höchstens 6 anzeigen
    eindeutig = {q["link"]: q for q in quellen}
    return list(eindeutig.values())[:6]


# ---------------------------------------------------------------------------
# 3. Routen (Adressen, die der Browser aufruft)
# ---------------------------------------------------------------------------
@app.before_request
def anmeldung_pruefen():
    """Ohne gültige Anmeldung kommt niemand an Jarvis (und deinen API-Schlüssel) heran."""
    if not PASSWORT or session.get("angemeldet") or request.path in OFFENE_PFADE:
        return None
    if request.path.startswith("/api/"):
        return jsonify({"fehler": "Nicht angemeldet"}), 401
    return redirect("/login")


LOGIN_SEITE = """<!doctype html><html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="theme-color" content="#000000">
<link rel="manifest" href="/manifest.webmanifest"><title>J.A.R.V.I.S. – Anmeldung</title>
<style>
body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#000;color:#f2e9e8;font-family:ui-monospace,monospace}
form{width:min(340px,90vw);display:flex;flex-direction:column;gap:14px;border:1px solid #3a1210;border-radius:14px;padding:28px;background:#0a0202}
h1{margin:0;color:#ff3b2f;letter-spacing:6px;font-size:22px;text-align:center}
label{font-size:12px;letter-spacing:2px;color:#b8a9a7}
input{height:48px;background:#000;border:1px solid #3a1210;border-radius:8px;color:#f2e9e8;font-size:16px;padding:0 14px}
input:focus{outline:none;border-color:#ff3b2f}
button{height:48px;border:1px solid #ff3b2f;border-radius:8px;background:#1c0907;color:#ff3b2f;font-family:inherit;letter-spacing:3px;cursor:pointer}
p{margin:0;color:#ffd27a;font-size:13px;text-align:center}
</style></head><body>
<form method="post"><h1>J.A.R.V.I.S.</h1>
<label for="pw">ZUGANGSCODE</label><input id="pw" name="passwort" type="password" autocomplete="current-password" autofocus>
<button type="submit">ENTSPERREN</button>{hinweis}</form></body></html>"""


@app.route("/login", methods=["GET", "POST"])
def login():
    if not PASSWORT:
        return redirect("/")
    hinweis = ""
    if request.method == "POST":
        ip = besucher_ip()
        if LOGIN_LIMIT.gesperrt(ip):
            hinweis = "<p>Zu viele Fehlversuche. Bitte in 15 Minuten erneut versuchen.</p>"
            return LOGIN_SEITE.replace("{hinweis}", hinweis), 429
        if hmac.compare_digest(request.form.get("passwort", "").encode(), PASSWORT.encode()):
            LOGIN_LIMIT.zuruecksetzen(ip)
            session.clear()             # neue Sitzung nach dem Login (Schutz vor Session Fixation)
            session.permanent = True
            session["angemeldet"] = True
            return redirect("/")
        LOGIN_LIMIT.merken(ip)
        time.sleep(1.5)  # bremst Rate-Versuche zusätzlich aus
        hinweis = "<p>Zugangscode falsch.</p>"
    return LOGIN_SEITE.replace("{hinweis}", hinweis)


@app.get("/manifest.webmanifest")
def manifest():
    """Damit Jarvis sich wie eine App auf den Handy-Startbildschirm legen lässt."""
    return send_from_directory(app.static_folder, "manifest.webmanifest", mimetype="application/manifest+json")


@app.after_request
def kein_cache(antwort):
    """Browser soll immer die neueste Version laden (wichtig, wenn wir etwas ändern)."""
    antwort.headers["Cache-Control"] = "no-store"
    antwort.headers.update(SICHERHEITS_HEADER)
    if os.getenv("RENDER"):
        antwort.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return antwort


@app.get("/")
def startseite():
    """Liefert das Cockpit-Interface aus."""
    return send_from_directory(app.static_folder, "index.html")


@app.get("/api/status")
def status():
    """Das Interface fragt beim Start, ob alles bereit ist."""
    return jsonify({"bereit": gemini is not None, "modell": MODELL, "ki_stimme": piper_stimme is not None,
                    "stufe": "kostenlos (Budget erreicht)" if aktiver_client() is gemini_frei else "Hauptschlüssel",
                    "stimmen": {"gemini": stimm_modul.GEMINI_STIMMEN if gemini is not None else {},
                                "edge": stimm_modul.EDGE_STIMMEN if stimm_modul.edge_tts else {}}})


@app.get("/api/lage")
def lage():
    """Brennpunkte für die Weltkarte im Cockpit."""
    try:
        return jsonify({"brennpunkte": brennpunkte()})
    except Exception as fehler:
        print(f"[Weltkarte] Fehler: {fehler}")
        return jsonify({"brennpunkte": [], "fehler": "Lage konnte nicht geladen werden"}), 200


@app.get("/api/werkzeugtest")
def werkzeugtest():
    """Testet alle Datenquellen einmal (nur nach Anmeldung erreichbar)."""
    from werkzeuge import (aktienkurs, edelmetall_preis, fussball, krypto_preis, rechnen, webseite_lesen,
                           websuche, wechselkurs, wetter, wikipedia)
    tests = {"rechnen": lambda: rechnen("5*5"), "gold": lambda: edelmetall_preis("gold"),
             "bitcoin": lambda: krypto_preis("bitcoin"), "wechselkurs": lambda: wechselkurs("USD", "EUR", 100),
             "aktie": lambda: aktienkurs("SAP"), "wetter": lambda: wetter("Berlin", 2),
             "wikipedia": lambda: wikipedia("Python (Programmiersprache)"), "websuche": lambda: websuche("Wetter Berlin"),
             "webseite": lambda: webseite_lesen("https://www.tagesschau.de")[:300],
             "fussball": lambda: fussball("bundesliga")[:400]}
    ergebnis = {}
    for name, test in tests.items():
        start = time.monotonic()
        try:
            ergebnis[name] = {"text": test()[:600], "sek": round(time.monotonic() - start, 1)}
        except Exception as fehler:
            ergebnis[name] = {"fehler": type(fehler).__name__}   # keine internen Details nach außen
    return jsonify(ergebnis)


@app.post("/api/sprich")
def sprich():
    """Wandelt Text in Sprache um.
    engine: 'gemini' (Google, am echtesten) -> bei Problemen automatisch 'edge' (Microsoft)
            'edge'   (Microsoft Neural-Stimme)
            'piper'  (Thorsten, nur auf dem Mac installiert)"""
    if not SPRICH_LIMIT.erlaubt(besucher_ip()):
        return jsonify({"fehler": "Zu viele Anfragen. Bitte kurz warten."}), 429
    daten = request.get_json(silent=True) or {}
    text = str(daten.get("text", "")).strip()[:1500]
    if not text:
        return jsonify({"fehler": "Kein Text"}), 400
    engine = str(daten.get("engine", "gemini"))
    wunsch_stimme = str(daten.get("stimme", ""))
    tempo = min(max(float(daten.get("tempo", 1.0) or 1.0), 0.5), 2.0)

    if engine == "piper":
        if piper_stimme is None:
            return jsonify({"fehler": "KI-Stimme Thorsten nicht installiert"}), 503
        from piper import SynthesisConfig
        laenge = min(max(float(daten.get("laenge", 1.0) or 1.0), 0.5), 2.0)
        puffer = io.BytesIO()
        with piper_sperre, wave.open(puffer, "wb") as wav_datei:
            piper_stimme.synthesize_wav(text, wav_datei, syn_config=SynthesisConfig(length_scale=laenge))
        return Response(puffer.getvalue(), mimetype="audio/wav", headers={"X-Stimme": "piper"})

    if engine == "gemini" and gemini is not None:
        try:
            start = time.monotonic()
            ton, art = stimm_modul.gemini_sprechen(aktiver_client(), text, wunsch_stimme or "Charon")
            print(f"[Stimme] Gemini {len(text)} Zeichen in {time.monotonic() - start:.1f} s", flush=True)
            return Response(ton, mimetype=art, headers={"X-Stimme": "gemini"})
        except Exception as fehler:
            print(f"[Stimme] Gemini-Stimme fehlgeschlagen, nehme Edge: {str(fehler)[:900]}", flush=True)
            wunsch_stimme = ""  # Gemini-Stimmname passt nicht zu Edge
    try:
        ton, art = stimm_modul.edge_sprechen(text, wunsch_stimme or "de-DE-ConradNeural", tempo)
        return Response(ton, mimetype=art, headers={"X-Stimme": "edge"})
    except Exception as fehler:
        print(f"[Stimme] Edge-Stimme fehlgeschlagen: {fehler}", flush=True)
        return jsonify({"fehler": "Server-Stimme gerade nicht verfügbar"}), 503


@app.post("/api/chat")
def chat():
    """Nimmt den Gesprächsverlauf entgegen und gibt Jarvis' Antwort zurück."""
    if gemini is None:
        return jsonify({"fehler": "Kein API-Schlüssel gefunden. Trag ihn in die Datei .env ein und starte Jarvis neu."}), 500

    if not CHAT_LIMIT.erlaubt(besucher_ip()):
        return jsonify({"fehler": "Zu viele Anfragen. Bitte kurz warten."}), 429

    daten = request.get_json(silent=True) or {}
    verlauf = daten.get("verlauf", [])
    if isinstance(verlauf, list):
        verlauf = verlauf[-MAX_NACHRICHTEN:]   # nur die letzten Nachrichten annehmen
    eingabe_fehler = verlauf_pruefen(verlauf)
    if eingabe_fehler:
        return jsonify({"fehler": eingabe_fehler}), 400
    inhalte = verlauf_zu_gemini(verlauf)
    if not inhalte:
        return jsonify({"fehler": "Keine Nachricht erhalten."}), 400

    # Weltnachrichten (RSS) mitgeben, wenn die Frage danach klingt.
    # Stufen: 1) volle Meldungen  2) nur Schlagzeilen  3) ohne Meldungen (mit ehrlichem Hinweis)
    letzte_frage = str(verlauf[-1].get("text", "")) if verlauf else ""
    stufen = [("ohne", "")]
    if braucht_nachrichten(letzte_frage):
        stufen = []
        voll = aktuelle_meldungen()
        if voll:
            stufen.append(("voll", voll))
        stufen.append(("ohne", "HINWEIS: Die Nachrichten-Feeds konnten gerade nicht verarbeitet werden. "
                               "Sag das ehrlich und erfinde keine aktuellen Meldungen."))

    antwort = genutztes_modell = None
    nachrichten_geladen = False
    letzter_fehler = None
    for name, block in stufen:
        anfrage = inhalte
        if block:
            text = ("AKTUELLE MELDUNGEN (automatisch aus Nachrichten-Feeds vieler Länder geladen, "
                    "nur diese für aktuelle Ereignisse verwenden):\n" + block) if name != "ohne" else block
            anfrage = inhalte[:-1] + [types.Content(role="user", parts=[types.Part(
                text=text + "\n\nMEINE FRAGE: " + letzte_frage)])]
        try:
            # bei mehreren Stufen bekommt jede nur einen Teil der Zeit
            antwort, genutztes_modell, _ = frage_gemini(anfrage, limit=60 if name == "voll" else 50)
            nachrichten_geladen = name in ("voll", "schlagzeilen")
            print(f"[Hinweis] Nachrichten-Stufe '{name}' erfolgreich.", flush=True)
            break
        except Exception as fehler:
            letzter_fehler = fehler
            print(f"[Hinweis] Nachrichten-Stufe '{name}' gescheitert: {str(fehler)[:80]}", flush=True)
            if not (ist_ueberlastet(fehler) or ist_zeitueberschreitung(fehler) or isinstance(fehler, TimeoutError)):
                break

    if antwort is None:
        fehler = letzter_fehler
        print(f"[Gemini-Fehler] {fehler}")
        if ist_ueberlastet(fehler) or ist_zeitueberschreitung(fehler) or isinstance(fehler, TimeoutError):
            return jsonify({"fehler": "Googles Server sind gerade überlastet. Versuch es in einer Minute nochmal."}), 503
        if ist_kontingent(fehler):
            return jsonify({"fehler": "Kostenloses Kontingent für heute aufgebraucht oder Modell nicht freigegeben. "
                                      "Siehe aistudio.google.com/rate-limit."}), 429
        return jsonify({"fehler": "Gemini hat gerade nicht geantwortet. Versuch es gleich nochmal."}), 502
    web_aktiv = bool(werkzeuge_benutzt(antwort))

    text = (antwort.text or "").strip() or "Ich habe gerade keine Antwort bekommen. Versuch es nochmal."
    return jsonify({"antwort": text, "quellen": quellen_auslesen(antwort),
                    "web": web_aktiv or nachrichten_geladen, "modell": genutztes_modell})


# ---------------------------------------------------------------------------
# Gemini fragen – mit Wiederholung und Ersatzmodellen
# ---------------------------------------------------------------------------
# Google-Websuche kostet im kostenlosen Tarif extra -> standardmäßig aus.
# Mit WEBSUCHE=an in .env bzw. bei Render einschalten (z. B. mit Abrechnung).
websuche_gesperrt = os.getenv("WEBSUCHE", "aus").strip().lower() != "an"
denken_einstellbar = True  # Denkstufe "niedrig" – wird abgeschaltet, falls ein Modell sie nicht kennt


def werkzeuge_benutzt(antwort) -> list:
    """Welche Werkzeuge hat Gemini für diese Antwort aufgerufen? (für Log und Anzeige)"""
    namen = []
    for inhalt in getattr(antwort, "automatic_function_calling_history", None) or []:
        for teil in inhalt.parts or []:
            if getattr(teil, "function_call", None):
                namen.append(teil.function_call.name)
    return namen


def ist_kontingent(fehler) -> bool:
    return "429" in str(fehler) or "RESOURCE_EXHAUSTED" in str(fehler)


def ist_nicht_vorhanden(fehler) -> bool:
    return "404" in str(fehler) or "NOT_FOUND" in str(fehler)


def ist_ueberlastet(fehler) -> bool:
    text = str(fehler)
    return "503" in text or "UNAVAILABLE" in text or "500" in text or "overloaded" in text.lower()


GESAMT_LIMIT_SEKUNDEN = 100  # spätestens dann gibt Jarvis eine klare Meldung


def ist_zeitueberschreitung(fehler) -> bool:
    text = str(fehler).lower()
    return "timeout" in text or "timed out" in text or "deadline" in text


def frage_gemini(inhalte, zusatz: str = "", limit: int = 80):
    """
    Zwei Runden über alle Modelle (Hauptmodell, Gemma, weitere Ersatzmodelle).
    Jeder Versuch höchstens 25 s, insgesamt höchstens 80 s.
    - Websuche abgelehnt (429)          -> ab sofort ohne Websuche
    - überlastet / Zeitüberschreitung   -> nächstes Modell (in Runde 2 nochmal)
    - Modell gibt es nicht / kein Kontingent -> Modell für diese Anfrage streichen
    Gibt (antwort, modellname, websuche_benutzt) zurück.
    """
    global websuche_gesperrt, denken_einstellbar
    letzter_fehler = None
    anleitung = anleitung_mit_datum() + zusatz
    start = time.monotonic()
    modelle = [MODELL] + [m for m in ERSATZ_MODELLE if m != MODELL]
    gestrichen = set()

    for runde in range(2):
        for modell in modelle:
            if modell in gestrichen:
                continue
            # keinen neuen Versuch starten, wenn er das Zeitlimit sprengen könnte (15 s pro Versuch)
            if time.monotonic() - start > min(limit, GESAMT_LIMIT_SEKUNDEN) - 45:
                print("[Hinweis] Zeitlimit erreicht – gebe auf.", flush=True)
                raise letzter_fehler or TimeoutError("Zeitlimit erreicht")
            mit_suche = False  # Google-Websuche ist im Gratis-Tarif gesperrt -> eigene Werkzeuge
            try:
                client = aktiver_client()
                antwort = client.models.generate_content(
                    model=modell,
                    contents=inhalte,
                    config=types.GenerateContentConfig(
                        system_instruction=anleitung,
                        # Jarvis' Werkzeuge: Gemini ruft sie selbst auf, das SDK führt sie aus
                        tools=ALLE_WERKZEUGE,
                        automatic_function_calling=types.AutomaticFunctionCallingConfig(maximum_remote_calls=6),
                        max_output_tokens=1500,
                        # kurz nachdenken -> viel schneller, im Gratis-Tarif weniger Abbrüche
                        thinking_config=(types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW)
                                         if denken_einstellbar else None),
                    ),
                )
                benutzt = werkzeuge_benutzt(antwort)
                if benutzt:
                    print(f"[Werkzeuge] {', '.join(benutzt)}", flush=True)
                dauer = time.monotonic() - start
                print(f"[Hinweis] Antwort von {modell} nach {dauer:.0f} s", flush=True)
                return antwort, modell, mit_suche

            except Exception as fehler:
                letzter_fehler = fehler
                kurz = str(fehler)[:80]
                if denken_einstellbar and "400" in str(fehler) and "think" in str(fehler).lower():
                    print("[Hinweis] Denkstufe wird nicht unterstützt – ohne weiter.", flush=True)
                    denken_einstellbar = False
                    continue
                if ist_budget_ende(fehler) and gemini_frei is not None and client is gemini:
                    budget_sperren()
                    continue
                if ist_nicht_vorhanden(fehler) or ist_kontingent(fehler):
                    print(f"[Hinweis] {modell} nicht nutzbar ({kurz}) – gestrichen.", flush=True)
                    gestrichen.add(modell)
                    continue
                if ist_ueberlastet(fehler) or ist_zeitueberschreitung(fehler):
                    print(f"[Hinweis] {modell} überlastet/zu langsam – nächstes Modell.", flush=True)
                    continue
                raise  # anderer Fehler (z. B. falscher Schlüssel) -> sofort melden
        if runde == 0:
            time.sleep(2)  # kurz durchatmen, dann zweite Runde

    raise letzter_fehler


# ---------------------------------------------------------------------------
# 4. Start
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    if not API_SCHLUESSEL:
        print("\n  ACHTUNG: Kein API-Schlüssel in .env gefunden. Jarvis startet, kann aber nicht antworten.\n")
    print(f"\n  Jarvis läuft auf  http://127.0.0.1:5050   (Modell: {MODELL})")
    print("  Beenden mit  Ctrl + C\n")
    # 127.0.0.1 = nur von deinem eigenen Mac erreichbar
    app.run(host="127.0.0.1", port=5050, debug=False)
