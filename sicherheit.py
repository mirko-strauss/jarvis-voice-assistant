"""
Sicherheit für Jarvis – an einer Stelle gesammelt.

1. RateLimiter      : begrenzt, wie oft eine IP-Adresse etwas tun darf
                      (Login-Versuche, Chat-Anfragen, Sprachausgabe).
2. verlauf_pruefen  : prüft, was der Browser schickt, bevor es an die KI geht
                      (Typ, Anzahl der Nachrichten, Länge).
3. SICHERHEITS_HEADER: HTTP-Header, die der Browser zum Schutz beachten soll.
"""

import threading
import time
from collections import defaultdict, deque


class RateLimiter:
    """Erlaubt pro Schlüssel (z. B. IP-Adresse) höchstens `max_anfragen` im Zeitfenster `fenster_sek`.

    Eselsbrücke: Ein Türsteher mit Strichliste. Jeder Strich verfällt nach dem Zeitfenster.
    """

    def __init__(self, max_anfragen: int, fenster_sek: float):
        self.max_anfragen = max_anfragen
        self.fenster_sek = fenster_sek
        self._zeiten = defaultdict(deque)
        self._sperre = threading.Lock()

    def _aufraeumen(self, schluessel: str, jetzt: float) -> deque:
        zeiten = self._zeiten[schluessel]
        while zeiten and jetzt - zeiten[0] > self.fenster_sek:
            zeiten.popleft()
        return zeiten

    def erlaubt(self, schluessel: str, jetzt: float | None = None) -> bool:
        """Zählt die Anfrage mit und sagt, ob sie erlaubt ist."""
        jetzt = time.monotonic() if jetzt is None else jetzt
        with self._sperre:
            zeiten = self._aufraeumen(schluessel, jetzt)
            if len(zeiten) >= self.max_anfragen:
                return False
            zeiten.append(jetzt)
            return True

    def gesperrt(self, schluessel: str, jetzt: float | None = None) -> bool:
        """Nur nachsehen (ohne mitzuzählen) – z. B. vor einem Login-Versuch."""
        jetzt = time.monotonic() if jetzt is None else jetzt
        with self._sperre:
            return len(self._aufraeumen(schluessel, jetzt)) >= self.max_anfragen

    def merken(self, schluessel: str, jetzt: float | None = None) -> None:
        """Einen Vorgang zählen – z. B. einen falschen Login-Versuch."""
        jetzt = time.monotonic() if jetzt is None else jetzt
        with self._sperre:
            self._aufraeumen(schluessel, jetzt).append(jetzt)

    def zuruecksetzen(self, schluessel: str) -> None:
        with self._sperre:
            self._zeiten.pop(schluessel, None)


MAX_NACHRICHTEN = 40      # so viele Einträge im Verlauf werden höchstens angenommen
MAX_ZEICHEN = 4000        # so lang darf eine einzelne Nachricht höchstens sein


def verlauf_pruefen(verlauf) -> str | None:
    """Gibt eine Fehlermeldung zurück, wenn der Verlauf nicht passt – sonst None."""
    if not isinstance(verlauf, list) or not verlauf:
        return "Keine Nachricht erhalten."
    if len(verlauf) > MAX_NACHRICHTEN:
        return "Zu viele Nachrichten im Verlauf."
    for eintrag in verlauf:
        if not isinstance(eintrag, dict):
            return "Ungültiges Format."
        if eintrag.get("rolle") not in ("nutzer", "jarvis"):
            return "Ungültiges Format."
        if not isinstance(eintrag.get("text", ""), str) or len(eintrag.get("text", "")) > MAX_ZEICHEN:
            return f"Eine Nachricht darf höchstens {MAX_ZEICHEN} Zeichen lang sein."
    return None


SICHERHEITS_HEADER = {
    "X-Content-Type-Options": "nosniff",                 # Browser rät keine Dateitypen
    "X-Frame-Options": "DENY",                           # Jarvis darf nicht in fremde Seiten eingebettet werden
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "microphone=(self), camera=(), geolocation=()",
}
