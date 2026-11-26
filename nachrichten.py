"""
Weltnachrichten für Jarvis – kostenlos über RSS-Feeds.

Idee: Statt einer (kostenpflichtigen) Websuche holt Jarvis die aktuellen
Schlagzeilen direkt von Nachrichtenseiten aus vielen Ländern und politischen
Richtungen. Gemini bekommt diese Meldungen und vergleicht sie kritisch.

Quellen ändern: einfach die Liste QUELLEN unten anpassen.
"""

import html
import re
import time
import unicodedata
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import feedparser

# (Name, Feed-Adresse, Land/Perspektive)
QUELLEN = [
    ("BBC World", "https://feeds.bbci.co.uk/news/world/rss.xml", "Großbritannien, öffentlich-rechtlich"),
    ("The Guardian", "https://www.theguardian.com/world/rss", "Großbritannien, linksliberal"),
    ("Fox News World", "https://moxie.foxnews.com/google-publisher/world.xml", "USA, konservativ"),
    ("The Intercept", "https://theintercept.com/feed/?rss", "USA, investigativ, machtkritisch"),
    ("Responsible Statecraft", "https://responsiblestatecraft.org/feed/", "USA, kritisch gegenüber US-Außenpolitik"),
    ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml", "Katar, arabische Perspektive"),
    ("Middle East Eye", "https://www.middleeasteye.net/rss", "Großbritannien/Nahost, regierungskritisch"),
    ("South China Morning Post", "https://www.scmp.com/rss/91/feed", "Hongkong/China"),
    ("Times of India", "https://timesofindia.indiatimes.com/rssfeeds/296589292.cms", "Indien"),
    ("France 24", "https://www.france24.com/en/rss", "Frankreich, staatlicher Auslandssender"),
    ("NZZ International", "https://www.nzz.ch/international.rss", "Schweiz, liberal-konservativ"),
    ("Deutsche Welle", "https://rss.dw.com/xml/rss-de-all", "Deutschland, staatlicher Auslandssender"),
    ("Tagesschau Ausland", "https://www.tagesschau.de/ausland/index~rss2.xml", "Deutschland, öffentlich-rechtlich"),
    ("Telepolis", "https://www.telepolis.de/news-atom.xml", "Deutschland, kritisch, unabhängig"),
    ("NachDenkSeiten", "https://www.nachdenkseiten.de/?feed=rss2", "Deutschland, regierungskritisch"),
]

MAX_PRO_QUELLE = 3        # Meldungen je Quelle
MAX_ALTER_STUNDEN = 36    # ältere Meldungen weglassen
CACHE_SEKUNDEN = 15 * 60  # Feeds höchstens alle 15 Minuten neu laden

_zwischenspeicher = {"zeit": 0.0, "daten": []}


def _ohne_html(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def _lade_quelle(quelle):
    name, adresse, perspektive = quelle
    try:
        anfrage = urllib.request.Request(adresse, headers={"User-Agent": "Mozilla/5.0 (Jarvis News Reader)"})
        with urllib.request.urlopen(anfrage, timeout=8) as antwort:
            feed = feedparser.parse(antwort.read())
    except Exception as fehler:
        print(f"[Nachrichten] {name} nicht erreichbar: {fehler}")
        return name, perspektive, []

    grenze = datetime.now(timezone.utc) - timedelta(hours=MAX_ALTER_STUNDEN)
    meldungen = []
    for eintrag in feed.entries:
        zeit = eintrag.get("published_parsed") or eintrag.get("updated_parsed")
        datum = datetime(*zeit[:6], tzinfo=timezone.utc) if zeit else None
        if datum and datum < grenze:
            continue
        titel = _ohne_html(eintrag.get("title", ""))
        kurz = _ohne_html(eintrag.get("summary", ""))[:160]
        if titel:
            meldungen.append((datum, titel, kurz))
        if len(meldungen) >= SPEICHER_PRO_QUELLE:
            break
    return name, perspektive, meldungen


SPEICHER_PRO_QUELLE = 15  # so viele merken wir uns (für die Stichwortsuche)


def _lade_alle():
    """Lädt alle Quellen parallel (höchstens alle 15 Minuten) und merkt sich das Ergebnis."""
    if time.time() - _zwischenspeicher["zeit"] < CACHE_SEKUNDEN and _zwischenspeicher.get("daten"):
        return _zwischenspeicher["daten"]
    with ThreadPoolExecutor(max_workers=8) as pool:
        ergebnisse = list(pool.map(_lade_quelle, QUELLEN))
    geladen = sum(1 for _, _, m in ergebnisse if m)
    print(f"[Nachrichten] {geladen} von {len(QUELLEN)} Quellen geladen.")
    if geladen:
        _zwischenspeicher.update(zeit=time.time(), daten=ergebnisse)
    return ergebnisse


def _sauber(text: str) -> str:
    """Entfernt unsichtbare Steuerzeichen, die manche Feeds mitliefern."""
    text = unicodedata.normalize("NFKC", text or "")
    return "".join(z for z in text if unicodedata.category(z)[0] != "C" or z in "\n")


def aktuelle_meldungen(nur_schlagzeilen: bool = False, max_pro_quelle: int = MAX_PRO_QUELLE) -> str:
    """Gibt die aktuellen Meldungen als Textblock für Gemini zurück.
    nur_schlagzeilen=True -> kompakte Fassung ohne Kurztext (Notfall-Stufe)."""
    zeilen = []
    for name, perspektive, meldungen in _lade_alle():
        if not meldungen:
            continue
        zeilen.append(f"\n## {name} ({perspektive})")
        for datum, titel, kurz in meldungen[:max_pro_quelle]:
            if nur_schlagzeilen:
                zeilen.append(f"- {_sauber(titel)}")
            else:
                stempel = datum.strftime("%d.%m. %H:%M UTC") if datum else "ohne Datum"
                zeilen.append(f"- [{stempel}] {_sauber(titel)} – {_sauber(kurz)}")
    return "\n".join(zeilen).strip()


# ---------------------------------------------------------------------------
# Brennpunkte für die Weltkarte: Welche Länder kommen in den Meldungen vor?
# (Name auf der Karte, Breitengrad, Längengrad, Suchmuster deutsch + englisch)
# ---------------------------------------------------------------------------
LAENDER = [
    ("USA", 39.0, -98.0, r"\busa\b|\bu\.s\.|united states|\bamerikan|vereinigte staaten|washington|white house|weißen? haus|pentagon|trump"),
    ("Kanada", 56.0, -106.0, r"\bcanad|\bkanad"),
    ("Mexiko", 23.6, -102.5, r"\bmexi[ck]"),
    ("Kuba", 21.5, -79.0, r"\bcuba|\bkuba"),
    ("Haiti", 19.0, -72.3, r"\bhaiti"),
    ("Venezuela", 7.0, -66.0, r"\bvenezuel"),
    ("Kolumbien", 4.6, -74.1, r"\bcolombia|\bkolumbi"),
    ("Brasilien", -10.0, -52.0, r"\bbrazil|\bbrasil"),
    ("Argentinien", -34.0, -64.0, r"\bargentin"),
    ("Grönland", 72.0, -40.0, r"\bgreenland|\bgrönland"),
    ("Großbritannien", 54.0, -2.0, r"\bbritain|\bbritish|\bbritisch|\bu\.k\.|\bgroßbritannien|\bengland|\blondon"),
    ("Frankreich", 46.6, 2.2, r"\bfrance\b|\bfrench\b|\bfrankreich|\bfranzös|\bmacron|\bparis\b"),
    ("Deutschland", 51.2, 10.4, r"\bgerman|\bdeutschland|\bdeutsch[e ]|\bbundesregierung|\bberlin\b|\bmerz\b"),
    ("Polen", 52.0, 19.4, r"\bpoland|\bpolish|\bpolen\b|\bpolnisch"),
    ("Ungarn", 47.2, 19.5, r"\bhungar|\bungarn|\borb[aá]n"),
    ("Serbien", 44.0, 20.9, r"\bserbi"),
    ("Kosovo", 42.6, 20.9, r"\bkosov"),
    ("Griechenland", 39.1, 21.8, r"\bgreece|\bgreek|\bgriechen"),
    ("Italien", 42.8, 12.6, r"\bital"),
    ("Spanien", 40.2, -3.7, r"\bspain|\bspanish|\bspanien"),
    ("Rumänien", 45.9, 24.9, r"\bromania|\brumän"),
    ("Moldau", 47.0, 28.4, r"\bmoldov|\bmoldau"),
    ("Belarus", 53.7, 28.0, r"\bbelarus|\bweißrussland|\blukaschenk|\blukashenk"),
    ("Ukraine", 49.0, 31.4, r"\bukrain|\bkyiv|\bkiew|\bselenskyj|\bzelensky"),
    ("Russland", 60.0, 90.0, r"\brussia|\brussland|\brussisch|\bkreml|\bkremlin|\bputin|\bmoscow|\bmoskau"),
    ("Georgien", 42.3, 43.4, r"\bgeorgia\b|\bgeorgien"),
    ("Armenien", 40.1, 45.0, r"\barmeni"),
    ("Aserbaidschan", 40.1, 47.6, r"\bazerbai|\baserbaid"),
    ("Türkei", 39.0, 35.2, r"\bturkey|\bturkish|\btürk|\bt[üu]rkiye|\berdo[gğ]an"),
    ("Syrien", 35.0, 38.5, r"\bsyri"),
    ("Libanon", 33.9, 35.8, r"\bleban|\blibanon|\bhezbollah|\bhisbollah"),
    ("Israel", 31.4, 34.9, r"\bisrael|\bnetanyahu|\bnetanjahu|\bidf\b"),
    ("Gaza / Palästina", 31.4, 34.4, r"\bgaza|\bpalästin|\bpalestin|\bhamas|\bwest bank|\bwestjordan"),
    ("Jordanien", 31.2, 36.5, r"\bjordan(?!ia)|\bjordanien"),
    ("Irak", 33.2, 43.7, r"\biraq|\birak"),
    ("Iran", 32.4, 53.7, r"\biran"),
    ("Saudi-Arabien", 23.9, 45.1, r"\bsaudi"),
    ("Jemen", 15.6, 48.0, r"\byemen|\bjemen|\bhouthi|\bhuthi"),
    ("Katar", 25.3, 51.2, r"\bqatar|\bkatar"),
    ("VAE", 23.4, 53.8, r"\bemirat|\bdubai|\babu dhabi|\buae\b|\bvae\b"),
    ("Ägypten", 26.8, 30.8, r"\begypt|\bägypt|\bkairo|\bcairo"),
    ("Libyen", 26.3, 17.2, r"\blibya|\blibyen"),
    ("Sudan", 15.5, 30.2, r"\bsudan"),
    ("Äthiopien", 9.1, 40.5, r"\bethiopi|\bäthiopi"),
    ("Somalia", 5.2, 46.2, r"\bsomali"),
    ("Kongo", -2.9, 23.7, r"\bcongo|\bkongo"),
    ("Nigeria", 9.1, 8.7, r"\bnigeria"),
    ("Sahel (Mali/Niger/Burkina)", 15.0, 0.0, r"\bmali\b|\bniger\b|\bburkina|\bsahel"),
    ("Südafrika", -30.6, 22.9, r"\bsouth africa|\bsüdafrika"),
    ("Afghanistan", 33.9, 67.7, r"\bafghan|\btaliban"),
    ("Pakistan", 30.4, 69.3, r"\bpakistan"),
    ("Indien", 21.0, 78.0, r"\bindia\b|\bindian\b|\bindien|\bindisch|\bmodi\b|\bdelhi"),
    ("Bangladesch", 23.7, 90.4, r"\bbangladesh|\bbangladesch"),
    ("Myanmar", 21.9, 96.0, r"\bmyanmar|\bburma"),
    ("China", 35.0, 104.0, r"\bchina|\bchines|\bbeijing|\bpeking|\bxi jinping"),
    ("Taiwan", 23.7, 121.0, r"\btaiwan"),
    ("Nordkorea", 40.3, 127.5, r"north korea|nordkorea|\bpjöngjang|\bpyongyang|\bkim jong"),
    ("Südkorea", 36.5, 127.9, r"south korea|südkorea|\bseoul"),
    ("Japan", 36.2, 138.3, r"\bjapan"),
    ("Philippinen", 12.9, 121.8, r"\bphilippin"),
    ("Vietnam", 14.1, 108.3, r"\bvietnam"),
    ("Indonesien", -2.5, 118.0, r"\bindonesi"),
    ("Australien", -25.3, 133.8, r"\baustrali"),
    ("Kasachstan", 48.0, 67.0, r"\bkazakh|\bkasach"),
]
_LAENDER_MUSTER = [(name, lat, lon, re.compile(muster, re.IGNORECASE)) for name, lat, lon, muster in LAENDER]


def brennpunkte(max_anzahl: int = 25) -> list:
    """Zählt, wie oft Länder in den aktuellen Meldungen vorkommen – für die Weltkarte."""
    treffer = {}
    for quelle, _perspektive, meldungen in _lade_alle():
        for _datum, titel, kurz in meldungen:
            text = f"{titel} {kurz}"
            for name, lat, lon, muster in _LAENDER_MUSTER:
                if muster.search(text):
                    eintrag = treffer.setdefault(name, {"land": name, "lat": lat, "lon": lon,
                                                        "anzahl": 0, "quellen": set(), "schlagzeilen": []})
                    eintrag["anzahl"] += 1
                    eintrag["quellen"].add(quelle)
                    if len(eintrag["schlagzeilen"]) < 3:
                        eintrag["schlagzeilen"].append(f"{quelle}: {titel}")
    liste = sorted(treffer.values(), key=lambda e: e["anzahl"], reverse=True)[:max_anzahl]
    for e in liste:
        e["quellen"] = sorted(e["quellen"])
    return liste


# Wann braucht Jarvis Nachrichten? (Stichworte in der Frage)
NACHRICHTEN_STICHWORTE = re.compile(
    r"nachricht|news|briefing|guten morgen|welt|politik|lage|krieg|konflikt|wirtschaft|"
    r"aktuell|meldung|schlagzeile|was ist los|was gibt.?s neues|prüf|usa|china|russland|"
    r"ukraine|israel|nahost|europa|eu\b|nato|wahl",
    re.IGNORECASE,
)


def braucht_nachrichten(frage: str) -> bool:
    return bool(NACHRICHTEN_STICHWORTE.search(frage or ""))


def meldungen_suchen(stichwort: str, max_treffer: int = 15) -> str:
    """Sucht in allen geladenen Meldungen nach einem Stichwort (Titel und Kurztext)."""
    woerter = [w.lower() for w in re.findall(r"\w+", stichwort or "") if len(w) > 2]
    treffer = []
    for name, perspektive, meldungen in _lade_alle():
        for datum, titel, kurz in meldungen:
            text = (titel + " " + kurz).lower()
            if woerter and all(w in text for w in woerter):
                stempel = datum.strftime("%d.%m. %H:%M UTC") if datum else "ohne Datum"
                treffer.append(f"- {name} ({perspektive}) [{stempel}] {_sauber(titel)} – {_sauber(kurz)}")
    if not treffer:
        return f"Keine aktuellen Meldungen zu '{stichwort}' in den 15 Quellen der letzten 36 Stunden."
    return "\n".join(treffer[:max_treffer])
