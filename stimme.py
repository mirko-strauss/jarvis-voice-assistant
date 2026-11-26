"""
Jarvis' Stimme – wandelt Text in Sprache um, auf dem Server (läuft also auch auf dem Handy).

Zwei kostenlose Wege:
  1. Google Gemini TTS  – klingt am echtesten, versteht Stil-Anweisungen ("ruhig, souverän ...").
                          Nutzt denselben GEMINI_API_KEY. Im Gratis-Tarif begrenzt pro Tag.
  2. Microsoft Edge TTS – natürliche Neural-Stimmen, ohne Schlüssel, praktisch unbegrenzt.
Klappt Gemini nicht (Limit, Überlastung), springt automatisch Edge ein.
"""

import asyncio
import base64
import io
import os
import time
import wave

TTS_MODELL = os.getenv("GEMINI_TTS_MODEL", "gemini-3.8-flash-lite-tts").strip()

# Sprechstil für Gemini – so soll Jarvis klingen
STIL = os.getenv("JARVIS_STIMMSTIL",
                 "calm, confident and smooth like an intelligent sports car AI, "
                 "slightly dry humour, clear German pronunciation, relaxed pace")

GEMINI_STIMMEN = {
    "Charon": "informativ, tief",
    "Orus": "bestimmt",
    "Algenib": "rau, kernig",
    "Iapetus": "klar",
    "Alnilam": "bestimmt, ruhig",
    "Sadaltager": "souverän, wissend",
    "Gacrux": "reif, erfahren",
    "Fenrir": "lebhaft",
    "Puck": "locker",
    "Kore": "bestimmt (weiblich)",
}
EDGE_STIMMEN = {
    "de-DE-ConradNeural": "Conrad – tief, ruhig",
    "de-DE-KillianNeural": "Killian – jung, klar",
    "de-DE-FlorianMultilingualNeural": "Florian – sehr natürlich",
}

try:
    import edge_tts
except ImportError:  # Paket fehlt -> nur Gemini
    edge_tts = None


GEMINI_TTS_MODELLE = [TTS_MODELL] + [m for m in ("gemini-3.8-flash-tts", "gemini-3.1-flash-tts-preview",
                                                  "gemini-2.5-flash-preview-tts") if m != TTS_MODELL]
_gemini_pause_bis = 0.0      # nach Fehlschlag Gemini kurz überspringen (spart Wartezeit)
_funktionierender_weg = None  # (modell, weg) – merkt sich, was zuletzt geklappt hat


def _als_wav(pcm: bytes, rate: int = 24000) -> bytes:
    puffer = io.BytesIO()
    with wave.open(puffer, "wb") as datei:
        datei.setnchannels(1)
        datei.setsampwidth(2)
        datei.setframerate(rate)
        datei.writeframes(pcm)
    return puffer.getvalue()


def _per_interactions(client, modell: str, text: str, stimme: str) -> bytes:
    antwort = client.interactions.create(
        api_version="v1beta",
        timeout=25,
        model=modell,
        input=[{
            "type": "user_input",
            "content": [{
                "type": "text",
                "text": text,
                "annotations": [{"type": "speech_metadata", "style": STIL}],
            }],
        }],
        response_format={"type": "audio"},
        generation_config={"speech_config": [{"voice": stimme}]},
    )
    return base64.b64decode(antwort.output_audio.data)


def _per_generate_content(client, modell: str, text: str, stimme: str) -> bytes:
    from google.genai import types
    antwort = client.models.generate_content(
        model=modell,
        contents=f"Sprich den folgenden deutschen Text {STIL}:\n{text}",
        config=types.GenerateContentConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=stimme))),
        ),
    )
    teil = antwort.candidates[0].content.parts[0].inline_data
    daten = teil.data if isinstance(teil.data, bytes) else base64.b64decode(teil.data)
    return daten if daten[:4] == b"RIFF" else _als_wav(daten)


def gemini_sprechen(client, text: str, stimme: str = "Charon") -> tuple[bytes, str]:
    """Gibt (WAV-Bytes, 'audio/wav') zurück. Probiert mehrere Modelle/Wege und merkt sich den, der klappt."""
    global _gemini_pause_bis, _funktionierender_weg
    if time.time() < _gemini_pause_bis:
        raise RuntimeError("Gemini-Stimme pausiert nach Fehler")
    if stimme not in GEMINI_STIMMEN:
        stimme = "Charon"
    versuche = [(m, w) for m in GEMINI_TTS_MODELLE for w in (_per_interactions, _per_generate_content)]
    if _funktionierender_weg:
        versuche.insert(0, _funktionierender_weg)
    fehler_liste = []
    start = time.monotonic()
    for modell, weg in versuche:
        if time.monotonic() - start > 30:
            break
        try:
            ton = weg(client, modell, text, stimme)
            if not ton.startswith(b"RIFF"):
                ton = _als_wav(ton)
            _funktionierender_weg = (modell, weg)
            return ton, "audio/wav"
        except Exception as fehler:
            fehler_liste.append(f"{modell}/{weg.__name__[5:]}: {str(fehler)[:160]}")
            if "429" in str(fehler) or "RESOURCE_EXHAUSTED" in str(fehler):
                break  # Tageslimit – andere Wege bringen nichts
    _gemini_pause_bis = time.time() + 600
    raise RuntimeError(" | ".join(fehler_liste))


def edge_sprechen(text: str, stimme: str = "de-DE-ConradNeural", tempo: float = 1.0) -> tuple[bytes, str]:
    """Gibt (MP3-Bytes, 'audio/mpeg') zurück."""
    if edge_tts is None:
        raise RuntimeError("edge-tts ist nicht installiert")
    if stimme not in EDGE_STIMMEN:
        stimme = "de-DE-ConradNeural"
    prozent = int(round((tempo - 1) * 100))
    rate = f"{'+' if prozent >= 0 else ''}{prozent}%"

    async def erzeugen():
        stuecke = []
        async for teil in edge_tts.Communicate(text, stimme, rate=rate).stream():
            if teil["type"] == "audio":
                stuecke.append(teil["data"])
        return b"".join(stuecke)

    daten = asyncio.run(erzeugen())
    if not daten:
        raise RuntimeError("Edge hat kein Audio geliefert")
    return daten, "audio/mpeg"
