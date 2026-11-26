"""
Jarvis' Werkzeuge – damit er rechnen und Live-Daten abrufen kann.

Gemini sieht von jeder Funktion den Namen, die Parameter und den Text in
den dreifachen Anführungszeichen. Daran entscheidet es selbst, wann es welches
Werkzeug benutzt. Alle Dienste hier sind kostenlos und brauchen keinen Schlüssel
(außer "andere_kis_fragen": dafür OPENROUTER_API_KEY in .env bzw. bei Render).
"""

import ast
import base64
import html
import ipaddress
import json
import math
import operator
import os
import re
import socket
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from nachrichten import aktuelle_meldungen, meldungen_suchen

BROWSER = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"


def _hole(adresse: str, timeout: int = 10, json_antwort: bool = True, kopf: dict | None = None,
          daten: bytes | None = None):
    """Lädt eine Adresse aus dem Internet (JSON oder Text)."""
    kopfzeilen = {"User-Agent": BROWSER, "Accept-Language": "de-DE,de;q=0.9,en;q=0.8"}
    kopfzeilen.update(kopf or {})
    anfrage = urllib.request.Request(adresse, headers=kopfzeilen, data=daten)
    with urllib.request.urlopen(anfrage, timeout=timeout) as antwort:
        inhalt = antwort.read(3_000_000)
        zeichensatz = antwort.headers.get_content_charset() or "utf-8"
    text = inhalt.decode(zeichensatz, errors="replace")
    return json.loads(text) if json_antwort else text


def _zahl(wert, stellen: int = 2) -> str:
    """1234.5 -> '1.234,50' (deutsch, gut vorlesbar)."""
    return f"{wert:,.{stellen}f}".replace(",", "X").replace(".", ",").replace("X", ".")


# ---------------------------------------------------------------------------
# Rechnen
# ---------------------------------------------------------------------------
_OPERATOREN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
               ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
               ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos}
_FUNKTIONEN = {"sqrt": math.sqrt, "wurzel": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan,
               "log": math.log, "log10": math.log10, "ln": math.log, "exp": math.exp, "abs": abs,
               "round": round, "runden": round, "min": min, "max": max, "fakultaet": math.factorial,
               "factorial": math.factorial}
_KONSTANTEN = {"pi": math.pi, "e": math.e}


def _auswerten(knoten):
    if isinstance(knoten, ast.Expression):
        return _auswerten(knoten.body)
    if isinstance(knoten, ast.Constant) and isinstance(knoten.value, (int, float)):
        return knoten.value
    if isinstance(knoten, ast.Name) and knoten.id in _KONSTANTEN:
        return _KONSTANTEN[knoten.id]
    if isinstance(knoten, ast.BinOp) and type(knoten.op) in _OPERATOREN:
        links, rechts = _auswerten(knoten.left), _auswerten(knoten.right)
        if isinstance(knoten.op, ast.Pow) and abs(rechts) > 1000:
            raise ValueError("Exponent zu groß")
        return _OPERATOREN[type(knoten.op)](links, rechts)
    if isinstance(knoten, ast.UnaryOp) and type(knoten.op) in _OPERATOREN:
        return _OPERATOREN[type(knoten.op)](_auswerten(knoten.operand))
    if isinstance(knoten, ast.Call) and isinstance(knoten.func, ast.Name) and knoten.func.id in _FUNKTIONEN:
        return _FUNKTIONEN[knoten.func.id](*[_auswerten(a) for a in knoten.args])
    raise ValueError("Nicht erlaubter Ausdruck")


def rechnen(ausdruck: str) -> str:
    """Rechnet einen mathematischen Ausdruck exakt aus. Immer benutzen, wenn gerechnet wird
    (auch Prozent, Zinsen, Umrechnungen). Schreibweise wie in Python: + - * / ** (Potenz) % (Rest),
    Klammern, sqrt(), log(), sin(), pi. Beispiele: '5*5', '1200*0.19', '(3.5+2)**2', 'sqrt(144)'."""
    try:
        ausdruck = ausdruck.replace(",", ".").replace("×", "*").replace("÷", "/").replace("^", "**")
        ergebnis = _auswerten(ast.parse(ausdruck, mode="eval"))
        if isinstance(ergebnis, float) and ergebnis.is_integer() and abs(ergebnis) < 1e15:
            ergebnis = int(ergebnis)
        return f"{ausdruck} = {ergebnis}"
    except Exception as fehler:
        return f"Konnte '{ausdruck}' nicht berechnen: {fehler}"


# ---------------------------------------------------------------------------
# Edelmetalle, Krypto, Wechselkurse, Aktien
# ---------------------------------------------------------------------------
_METALLE = {"gold": "XAU", "silber": "XAG", "silver": "XAG", "platin": "XPT", "platinum": "XPT",
            "palladium": "XPD", "kupfer": "HG"}
_UNZE_GRAMM = 31.1034768


def _usd_in_eur() -> float | None:
    try:
        return _hole("https://api.frankfurter.dev/v1/latest?from=USD&to=EUR")["rates"]["EUR"]
    except Exception:
        return None


def edelmetall_preis(metall: str = "gold") -> str:
    """Aktueller Weltmarktpreis (Spotpreis) für Gold, Silber, Platin, Palladium oder Kupfer –
    in US-Dollar und Euro, pro Feinunze und pro Gramm."""
    symbol = _METALLE.get(metall.strip().lower(), metall.strip().upper())
    try:
        daten = _hole(f"https://api.gold-api.com/price/{symbol}")
    except Exception as fehler:
        return f"Preis für {metall} gerade nicht abrufbar ({fehler})."
    usd = float(daten["price"])
    kurs = _usd_in_eur()
    zeilen = [f"{daten.get('name', metall)} ({symbol}), Stand {daten.get('updatedAt', 'unbekannt')} (Quelle: gold-api.com):"]
    if symbol == "HG":
        zeilen.append(f"{_zahl(usd, 3)} US-Dollar pro Pfund")
    else:
        zeilen.append(f"{_zahl(usd)} US-Dollar pro Feinunze, {_zahl(usd / _UNZE_GRAMM)} US-Dollar pro Gramm")
        if kurs:
            zeilen.append(f"{_zahl(usd * kurs)} Euro pro Feinunze, {_zahl(usd * kurs / _UNZE_GRAMM)} Euro pro Gramm "
                          f"(EZB-Kurs 1 USD = {kurs} EUR)")
    return "\n".join(zeilen)


_KRYPTO_KUERZEL = {"bitcoin": "BTC", "ethereum": "ETH", "ether": "ETH", "solana": "SOL", "ripple": "XRP",
                   "xrp": "XRP", "cardano": "ADA", "dogecoin": "DOGE", "litecoin": "LTC", "polkadot": "DOT",
                   "chainlink": "LINK", "tron": "TRX", "monero": "XMR", "avalanche": "AVAX", "polygon": "POL",
                   "tether": "USDT", "usdc": "USDC", "bnb": "BNB", "shiba": "SHIB"}


def _krypto_kraken(kuerzel: str) -> str:
    """Ersatzquelle Kraken (Börse), falls CoinGecko blockt."""
    paar = ("XBT" if kuerzel == "BTC" else kuerzel) + "EUR"
    daten = _hole("https://api.kraken.com/0/public/Ticker?pair=" + paar)
    if daten.get("error") or not daten.get("result"):
        raise ValueError(", ".join(daten.get("error") or ["kein Ergebnis"]))
    t = next(iter(daten["result"].values()))
    letzter, eroeffnung = float(t["c"][0]), float(t["o"])
    return (f"{kuerzel}: {_zahl(letzter)} Euro, {_zahl((letzter / eroeffnung - 1) * 100)} Prozent seit Mitternacht (UTC), "
            f"Tagesspanne {_zahl(float(t['l'][1]))} bis {_zahl(float(t['h'][1]))} Euro (Quelle: Kraken).")


def krypto_preis(name: str = "bitcoin") -> str:
    """Aktueller Kurs einer Kryptowährung (z. B. Bitcoin, Ethereum, Solana, XRP) in Euro und
    US-Dollar inklusive Veränderung der letzten 24 Stunden. Quelle: CoinGecko, sonst Kraken."""
    try:
        suche = _hole("https://api.coingecko.com/api/v3/search?query=" + urllib.parse.quote(name))
        muenzen = suche.get("coins", [])
        if not muenzen:
            return f"Keine Kryptowährung '{name}' gefunden."
        kennung, anzeige = muenzen[0]["id"], muenzen[0]["name"]
        daten = _hole("https://api.coingecko.com/api/v3/simple/price?ids=" + kennung +
                      "&vs_currencies=eur,usd&include_24hr_change=true&include_market_cap=true")[kennung]
    except Exception as fehler:
        kuerzel = _KRYPTO_KUERZEL.get(name.strip().lower(), name.strip().upper())
        try:
            return _krypto_kraken(kuerzel)
        except Exception as fehler2:
            return f"Kryptokurs gerade nicht abrufbar (CoinGecko: {fehler}; Kraken: {fehler2})."
    aenderung = daten.get("eur_24h_change")
    text = f"{anzeige}: {_zahl(daten['eur'])} Euro bzw. {_zahl(daten['usd'])} US-Dollar"
    if aenderung is not None:
        text += f", {_zahl(aenderung)} Prozent in 24 Stunden"
    if daten.get("eur_market_cap"):
        text += f", Marktwert {_zahl(daten['eur_market_cap'] / 1e9, 1)} Milliarden Euro"
    return text + " (Quelle: CoinGecko)."


def wechselkurs(von: str = "EUR", nach: str = "USD", betrag: float = 1.0) -> str:
    """Rechnet Währungen um mit den offiziellen Referenzkursen der Europäischen Zentralbank.
    Währungen als 3-Buchstaben-Code (EUR, USD, CHF, GBP, JPY, CNY, TRY, PLN …). Rubel liefert die EZB nicht."""
    von, nach = von.strip().upper(), nach.strip().upper()
    try:
        daten = _hole(f"https://api.frankfurter.dev/v1/latest?from={von}&to={nach}&amount={betrag}")
        wert = daten["rates"][nach]
    except Exception as fehler:
        return f"Wechselkurs {von}->{nach} gerade nicht abrufbar ({fehler})."
    return f"{_zahl(betrag)} {von} = {_zahl(wert, 4)} {nach} (EZB-Referenzkurs vom {daten.get('date')})."


_ONVISTA_PFAD = {"STOCK": "stocks", "INDEX": "indices", "FUND": "funds"}


def _aktie_onvista(name_oder_symbol: str) -> str:
    suche = _hole("https://api.onvista.de/api/v1/instruments/search/facet?searchValue=" +
                  urllib.parse.quote(name_oder_symbol))
    treffer = None
    for facette in suche.get("facets", []):
        for r in facette.get("results") or []:
            if r.get("entityType") in _ONVISTA_PFAD and r.get("isin"):
                treffer = r
                break
        if treffer:
            break
    if not treffer:
        raise ValueError("nichts gefunden")
    daten = _hole(f"https://api.onvista.de/api/v1/{_ONVISTA_PFAD[treffer['entityType']]}/ISIN:{treffer['isin']}/snapshot")
    q = daten["quote"]
    text = (f"{daten['instrument'].get('name', treffer['name'])} (ISIN {treffer['isin']}, {q.get('market', {}).get('name', '')}): "
            f"{_zahl(q['last'])} {q.get('isoCurrency', '')}")
    if q.get("performancePct") is not None:
        text += f", {_zahl(q['performancePct'])} Prozent zum Vortag"
    if q.get("lowPrice1Year") and q.get("highPrice1Year"):
        text += f", 52 Wochen: {_zahl(q['lowPrice1Year'])} bis {_zahl(q['highPrice1Year'])}"
    if q.get("performance1YearPct") is not None:
        text += f", {_zahl(q['performance1YearPct'])} Prozent in einem Jahr"
    return text + f" (Stand {str(q.get('datetimeLast', ''))[:16].replace('T', ' ')} UTC, Quelle: onvista)."


def _aktie_yahoo(name_oder_symbol: str) -> str:
    suche = _hole("https://query1.finance.yahoo.com/v1/finance/search?quotesCount=5&newsCount=0&q=" +
                  urllib.parse.quote(name_oder_symbol))
    treffer = [q for q in suche.get("quotes", []) if q.get("symbol")]
    if not treffer:
        raise ValueError("nichts gefunden")
    wahl = next((q for q in treffer if str(q["symbol"]).endswith(".DE")), treffer[0])
    symbol = wahl["symbol"]
    daten = _hole(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?range=1d&interval=1d")
    meta = daten["chart"]["result"][0]["meta"]
    preis, vortag = meta.get("regularMarketPrice"), meta.get("chartPreviousClose") or meta.get("previousClose")
    text = f"{wahl.get('shortname') or wahl.get('longname') or symbol} ({symbol}, {meta.get('fullExchangeName', '')}): " \
           f"{_zahl(preis)} {meta.get('currency', '')}"
    if preis and vortag:
        text += f", {_zahl((preis / vortag - 1) * 100)} Prozent zum Vortag"
    if meta.get("fiftyTwoWeekLow") and meta.get("fiftyTwoWeekHigh"):
        text += f", 52 Wochen: {_zahl(meta['fiftyTwoWeekLow'])} bis {_zahl(meta['fiftyTwoWeekHigh'])}"
    return text + " (Quelle: Yahoo Finance, kann verzögert sein)."


def aktienkurs(name_oder_symbol: str) -> str:
    """Aktueller Kurs einer Aktie, eines Index oder ETFs (z. B. 'Apple', 'SAP', 'DAX',
    'S&P 500', 'Nvidia') mit Tagesveränderung und 52-Wochen-Spanne. Quelle: onvista, sonst Yahoo Finance."""
    fehler_liste = []
    for quelle in (_aktie_onvista, _aktie_yahoo):
        try:
            return quelle(name_oder_symbol)
        except Exception as fehler:
            fehler_liste.append(f"{quelle.__name__[7:]}: {fehler}")
    return f"Kurs für '{name_oder_symbol}' gerade nicht abrufbar ({'; '.join(fehler_liste)})."


# ---------------------------------------------------------------------------
# Wetter
# ---------------------------------------------------------------------------
_WETTER = {0: "klar", 1: "überwiegend klar", 2: "teils bewölkt", 3: "bedeckt", 45: "Nebel", 48: "Reifnebel",
           51: "leichter Niesel", 53: "Niesel", 55: "starker Niesel", 61: "leichter Regen", 63: "Regen",
           65: "starker Regen", 66: "gefrierender Regen", 67: "starker gefrierender Regen", 71: "leichter Schneefall",
           73: "Schneefall", 75: "starker Schneefall", 77: "Schneegriesel", 80: "leichte Schauer", 81: "Schauer",
           82: "heftige Schauer", 85: "Schneeschauer", 86: "starke Schneeschauer", 95: "Gewitter",
           96: "Gewitter mit Hagel", 99: "schweres Gewitter mit Hagel"}


def _wetter_wttr(ort: str, tage: int) -> str:
    daten = _hole(f"https://wttr.in/{urllib.parse.quote(ort)}?format=j1&lang=de")
    j = daten["current_condition"][0]
    gebiet = daten.get("nearest_area", [{}])[0]
    name = gebiet.get("areaName", [{"value": ort}])[0]["value"]
    land = gebiet.get("country", [{"value": ""}])[0]["value"]
    beschreibung = (j.get("lang_de") or j.get("weatherDesc") or [{"value": ""}])[0]["value"]
    zeilen = [f"{name} ({land}), jetzt: {j['temp_C']} Grad, gefühlt {j['FeelsLikeC']} Grad, {beschreibung}, "
              f"Wind {j['windspeedKmph']} km/h, Luftfeuchte {j['humidity']} Prozent."]
    for tag in daten.get("weather", [])[:tage]:
        mittag = tag["hourly"][len(tag["hourly"]) // 2]
        text = (mittag.get("lang_de") or mittag.get("weatherDesc") or [{"value": ""}])[0]["value"]
        regen = max(int(h.get("chanceofrain", 0)) for h in tag["hourly"])
        zeilen.append(f"{tag['date']}: {text}, {tag['mintempC']} bis {tag['maxtempC']} Grad, Regenrisiko {regen} Prozent")
    return "\n".join(zeilen) + "\n(Quelle: wttr.in)"


def _wetter_openmeteo(ort: str, tage: int) -> str:
    orte = _hole("https://geocoding-api.open-meteo.com/v1/search?count=1&language=de&name=" +
                 urllib.parse.quote(ort)).get("results") or []
    if not orte:
        raise ValueError(f"Ort '{ort}' nicht gefunden")
    o = orte[0]
    daten = _hole(f"https://api.open-meteo.com/v1/forecast?latitude={o['latitude']}&longitude={o['longitude']}"
                  "&current=temperature_2m,apparent_temperature,weather_code,wind_speed_10m,relative_humidity_2m"
                  "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"
                  f"&timezone=auto&forecast_days={tage}")
    j = daten["current"]
    zeilen = [f"{o['name']} ({o.get('country', '')}), jetzt: {_zahl(j['temperature_2m'], 0)} Grad, gefühlt "
              f"{_zahl(j['apparent_temperature'], 0)} Grad, {_WETTER.get(j['weather_code'], 'unbekannt')}, "
              f"Wind {_zahl(j['wind_speed_10m'], 0)} km/h, Luftfeuchte {j['relative_humidity_2m']} Prozent."]
    t = daten["daily"]
    for i, datum in enumerate(t["time"]):
        zeilen.append(f"{datum}: {_WETTER.get(t['weather_code'][i], 'unbekannt')}, {_zahl(t['temperature_2m_min'][i], 0)} "
                      f"bis {_zahl(t['temperature_2m_max'][i], 0)} Grad, Regenrisiko {t['precipitation_probability_max'][i]} Prozent")
    return "\n".join(zeilen) + "\n(Quelle: Open-Meteo)"


def wetter(ort: str = "Berlin", tage: int = 3) -> str:
    """Aktuelles Wetter und Vorhersage (bis 3 Tage, mit Open-Meteo bis 7) für einen Ort weltweit.
    Ohne Ortsangabe wird Berlin verwendet."""
    tage = max(1, min(int(tage or 3), 7))
    fehler_liste = []
    quellen = (_wetter_openmeteo, _wetter_wttr) if tage > 3 else (_wetter_wttr, _wetter_openmeteo)
    for quelle in quellen:
        try:
            return quelle(ort, tage)
        except Exception as fehler:
            fehler_liste.append(f"{quelle.__name__[8:]}: {fehler}")
    return f"Wetter gerade nicht abrufbar ({'; '.join(fehler_liste)})."


# ---------------------------------------------------------------------------
# Wissen: Wikipedia, Websuche, Webseite lesen
# ---------------------------------------------------------------------------
def wikipedia(suchbegriff: str, sprache: str = "de") -> str:
    """Sucht einen Artikel in Wikipedia und gibt die Einleitung zurück (Fakten, Geschichte, Personen,
    Länder, Begriffe). sprache 'de' oder 'en' (englisch ist oft ausführlicher, z. B. bei internationalen
    Themen). Achtung: Wikipedia ist bei politisch umstrittenen Themen nicht neutral – kritisch einordnen."""
    sprache = "en" if sprache.lower().startswith("en") else "de"
    basis = f"https://{sprache}.wikipedia.org/w/api.php?format=json&"
    try:
        suche = _hole(basis + "action=query&list=search&srlimit=3&srsearch=" + urllib.parse.quote(suchbegriff))
        ergebnisse = suche["query"]["search"]
        if not ergebnisse:
            return f"Kein Wikipedia-Artikel zu '{suchbegriff}' gefunden."
        titel = ergebnisse[0]["title"]
        seite = _hole(basis + "action=query&prop=extracts&exintro=1&explaintext=1&redirects=1&titles=" +
                      urllib.parse.quote(titel))
        text = next(iter(seite["query"]["pages"].values())).get("extract", "")
    except Exception as fehler:
        return f"Wikipedia gerade nicht erreichbar ({fehler})."
    weitere = ", ".join(e["title"] for e in ergebnisse[1:])
    return f"Wikipedia ({sprache}) – {titel}:\n{text[:2500]}" + (f"\n(Weitere Artikel: {weitere})" if weitere else "")


def _suche_ddg(suchbegriff: str) -> list:
    seite = _hole("https://html.duckduckgo.com/html/?kl=de-de&q=" + urllib.parse.quote(suchbegriff),
                  json_antwort=False)
    treffer = []
    for block in re.findall(r'<div class="result results_links.*?</div>\s*</div>', seite, re.S):
        link = re.search(r'class="result__a" href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not link:
            continue
        adresse = html.unescape(link.group(1))
        if "uddg=" in adresse:
            adresse = urllib.parse.unquote(adresse.split("uddg=")[1].split("&")[0])
        if "duckduckgo.com/y.js" in adresse or "ad_domain" in adresse:
            continue  # Werbung überspringen
        schnipsel = re.search(r'class="result__snippet"[^>]*>(.*?)</a>', block, re.S)
        titel = html.unescape(re.sub(r"<.*?>", "", link.group(2))).strip()
        kurz = html.unescape(re.sub(r"<.*?>", "", schnipsel.group(1))).strip() if schnipsel else ""
        treffer.append((titel, adresse, kurz))
    return treffer


def _suche_bing(suchbegriff: str) -> list:
    seite = _hole("https://www.bing.com/search?setlang=de&cc=DE&q=" + urllib.parse.quote(suchbegriff),
                  json_antwort=False)
    treffer = []
    for block in seite.split('<li class="b_algo"')[1:]:
        link = re.search(r'<h2[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not link:
            continue
        adresse = html.unescape(link.group(1))
        echte = re.search(r"[?&]u=a1([^&]+)", adresse)
        if echte:  # Bing-Umleitung -> echte Adresse (base64)
            kodiert = echte.group(1)
            try:
                adresse = base64.urlsafe_b64decode(kodiert + "=" * (-len(kodiert) % 4)).decode()
            except Exception:
                pass
        schnipsel = re.search(r"<p[^>]*>(.*?)</p>", block, re.S)
        titel = html.unescape(re.sub(r"<.*?>", "", link.group(2))).strip()
        kurz = html.unescape(re.sub(r"<.*?>", "", schnipsel.group(1))).strip() if schnipsel else ""
        treffer.append((titel, adresse, kurz))
    return treffer


def websuche(suchbegriff: str) -> str:
    """Sucht im Internet und gibt die besten Treffer mit Titel, Adresse und Kurztext zurück.
    Für alles Aktuelle oder Spezielle, das die anderen Werkzeuge nicht abdecken (z. B. Spritpreise,
    Öffnungszeiten, Produkte, Ereignisse, Personen). Bei Bedarf danach 'webseite_lesen' mit der
    Adresse des besten Treffers aufrufen."""
    fehler_liste = []
    for name, quelle in (("DuckDuckGo", _suche_ddg), ("Bing", _suche_bing)):
        try:
            treffer = quelle(suchbegriff)
        except Exception as fehler:
            fehler_liste.append(f"{name}: {fehler}")
            continue
        if treffer:
            zeilen = [f"- {t} | {a}\n  {k}" for t, a, k in treffer[:6]]
            return f"Suchtreffer ({name}):\n" + "\n".join(zeilen)
        fehler_liste.append(f"{name}: keine Treffer")
    return f"Websuche für '{suchbegriff}' ohne Ergebnis ({'; '.join(fehler_liste)})."


def _oeffentliche_adresse(adresse: str) -> bool:
    """Schutz: keine internen Adressen (localhost, Heimnetz, Server-intern) abrufen."""
    teile = urllib.parse.urlparse(adresse)
    if teile.scheme not in ("http", "https") or not teile.hostname:
        return False
    try:
        for info in socket.getaddrinfo(teile.hostname, None):
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return False
    except Exception:
        return False
    return True


def webseite_lesen(adresse: str) -> str:
    """Lädt eine Webseite und gibt ihren Text zurück (max. etwa 5000 Zeichen), z. B. einen Artikel aus
    den Suchtreffern, um Details nachzulesen."""
    if not _oeffentliche_adresse(adresse):
        return "Diese Adresse darf ich nicht abrufen."
    try:
        seite = _hole(adresse, json_antwort=False, timeout=12)
    except Exception as fehler:
        return f"Seite nicht abrufbar ({fehler})."
    seite = re.sub(r"(?is)<(script|style|noscript|svg|header|footer|nav|form)[^>]*>.*?</\1>", " ", seite)
    titel = re.search(r"(?is)<title[^>]*>(.*?)</title>", seite)
    text = html.unescape(re.sub(r"<[^>]+>", " ", seite))
    text = re.sub(r"\s+", " ", text).strip()
    return f"Seite: {html.unescape(titel.group(1)).strip() if titel else adresse}\n{text[:5000]}"


# ---------------------------------------------------------------------------
# Nachrichten und Sport
# ---------------------------------------------------------------------------
def nachrichten(stichwort: str = "") -> str:
    """Aktuelle Meldungen der letzten 36 Stunden aus 15 Quellen vieler Länder und Richtungen
    (BBC, Guardian, Fox News, The Intercept, Responsible Statecraft, Al Jazeera, Middle East Eye,
    South China Morning Post, Times of India, France 24, NZZ, Deutsche Welle, Tagesschau, Telepolis,
    NachDenkSeiten). Mit Stichwort (z. B. 'Ukraine', 'Gaza', 'Zölle'): nur passende Meldungen.
    Ohne Stichwort: Überblick über alle Quellen."""
    if stichwort.strip():
        return meldungen_suchen(stichwort)
    return aktuelle_meldungen() or "Die Nachrichten-Feeds sind gerade nicht erreichbar."


_LIGEN = {"bundesliga": "bl1", "1. bundesliga": "bl1", "2. bundesliga": "bl2", "3. liga": "bl3",
          "bl1": "bl1", "bl2": "bl2", "bl3": "bl3"}


def fussball(liga: str = "bundesliga") -> str:
    """Tabelle und Ergebnisse des aktuellen Spieltags für die 1. Bundesliga, 2. Bundesliga oder 3. Liga.
    Quelle: OpenLigaDB."""
    kuerzel = _LIGEN.get(liga.strip().lower(), "bl1")
    try:
        spiele = _hole(f"https://api.openligadb.de/getmatchdata/{kuerzel}")
        saison = spiele[0]["leagueSeason"] if spiele else None
        tabelle = _hole(f"https://api.openligadb.de/getbltable/{kuerzel}/{saison}") if saison else []
    except Exception as fehler:
        return f"Fußballdaten gerade nicht abrufbar ({fehler})."
    zeilen = []
    if spiele:
        zeilen.append(f"{spiele[0].get('leagueName', '')}, {spiele[0]['group']['groupName']}:")
        for s in spiele:
            tore = [e for e in s.get("matchResults", []) if e.get("resultTypeID") == 2] or s.get("matchResults", [])
            stand = f"{tore[-1]['pointsTeam1']}:{tore[-1]['pointsTeam2']}" if tore else "noch nicht gespielt"
            zeilen.append(f"- {s['team1']['teamName']} gegen {s['team2']['teamName']}: {stand} ({s['matchDateTime'][:10]})")
    if tabelle:
        zeilen.append("Tabelle:")
        for platz, t in enumerate(tabelle, 1):
            zeilen.append(f"{platz}. {t['teamName']} {t['points']} Punkte ({t['matches']} Spiele, Tore {t['goals']}:{t['opponentGoals']})")
    return "\n".join(zeilen) + "\n(Quelle: OpenLigaDB)" if zeilen else "Keine Fußballdaten gefunden."


# ---------------------------------------------------------------------------
# Andere KIs fragen (über OpenRouter, kostenlose Modelle)
# ---------------------------------------------------------------------------
OPENROUTER_SCHLUESSEL = os.getenv("OPENROUTER_API_KEY", "").strip()
# Kostenlose Modelle verschiedener Herkunft – die Gratis-Liste ändert sich ab und zu,
# deshalb in .env / bei Render über OPENROUTER_MODELLE änderbar (kommagetrennt).
ANDERE_KIS = [m.strip() for m in os.getenv(
    "OPENROUTER_MODELLE",
    "baidu/ernie-5.5-flash-preview:free,nvidia/nemotron-3-ultra-550b-a55b:free,inclusionai/ling-3.2-flash:free",
).split(",") if m.strip()]
_HERKUNFT = {"baidu": "Baidu, China", "nvidia": "NVIDIA, USA", "inclusionai": "Ant Group, China",
             "deepseek": "DeepSeek, China", "qwen": "Alibaba, China", "mistralai": "Mistral, Frankreich",
             "meta-llama": "Meta, USA", "google": "Google, USA", "moonshotai": "Moonshot, China",
             "z-ai": "Zhipu, China", "x-ai": "xAI, USA", "openai": "OpenAI, USA"}


def _frage_eine_ki(modell: str, frage: str) -> str:
    herkunft = _HERKUNFT.get(modell.split("/")[0], modell.split("/")[0])
    try:
        daten = _hole("https://openrouter.ai/api/v1/chat/completions", timeout=40,
                      kopf={"Authorization": f"Bearer {OPENROUTER_SCHLUESSEL}", "Content-Type": "application/json",
                            "X-Title": "Jarvis"},
                      daten=json.dumps({"model": modell, "max_tokens": 600, "messages": [
                          {"role": "system", "content": "Antworte auf Deutsch, sachlich, kritisch und knapp "
                                                        "(höchstens 150 Wörter). Nenne auch Gegenpositionen."},
                          {"role": "user", "content": frage}]}).encode())
        text = daten["choices"][0]["message"]["content"].strip()
        return f"### {modell} ({herkunft}):\n{text}"
    except Exception as fehler:
        return f"### {modell} ({herkunft}): keine Antwort ({str(fehler)[:100]})"


def andere_kis_fragen(frage: str) -> str:
    """Stellt eine Frage gleichzeitig an mehrere andere KI-Modelle aus verschiedenen Ländern und Firmen
    (z. B. aus China und den USA). Benutzen, wenn der Nutzer eine zweite Meinung, andere KIs oder einen
    Vergleich will, und bei umstrittenen Themen, um unterschiedliche Sichtweisen gegenüberzustellen."""
    if not OPENROUTER_SCHLUESSEL:
        return "Andere KIs sind noch nicht verbunden (OPENROUTER_API_KEY fehlt)."
    with ThreadPoolExecutor(max_workers=len(ANDERE_KIS)) as pool:
        antworten = list(pool.map(lambda m: _frage_eine_ki(m, frage), ANDERE_KIS))
    return "\n\n".join(antworten)


# Alle Werkzeuge, die Jarvis benutzen darf
ALLE_WERKZEUGE = [rechnen, edelmetall_preis, krypto_preis, wechselkurs, aktienkurs, wetter, wikipedia,
                  websuche, webseite_lesen, nachrichten, fussball, andere_kis_fragen]
