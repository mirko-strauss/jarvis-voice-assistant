# J.A.R.V.I.S. – AI Voice Assistant

A personal voice assistant in the browser: you speak or type, Jarvis answers out loud – using live data from real tools instead of guessing.
Built with **Python/Flask** and **Google Gemini** (function calling). The interface is in German and installable on a phone as a web app.

![J.A.R.V.I.S. – cockpit with world map and chat](screenshots/jarvis-vorschau.jpg)

## Screenshots

| Start with world map | Spoken answer |
|---|---|
| ![Start screen with world map](screenshots/1-start-weltkarte.jpg) | ![Answer with voice output](screenshots/2-antwort-sprachausgabe.jpg) |
| **World situation / hotspots** | **Voice settings** |
| ![World news hotspots](screenshots/3-weltlage-brennpunkt.jpg) | ![Voice settings](screenshots/4-stimme-einstellungen.jpg) |

## What it does

- **Voice in, voice out** – speech recognition in the browser, spoken answers with an adjustable "sci-fi" voice (speed, pitch, effect)
- **Live data through tools** – the AI decides on its own which tool to call:
  - calculator (safe expression parser, no `eval`)
  - stock prices, crypto, precious metals, exchange rates
  - weather, Wikipedia, web search + page reader
  - news from 15 RSS sources, Bundesliga table and results
  - optional: ask other AI models for a second opinion (via OpenRouter)
- **Fact check mode** – "Faktencheck: …" checks a claim against news, Wikipedia and web search and gives a short verdict with sources
- **Morning briefing** – "Guten Morgen" gives date and the top news of the day
- **World map** – interactive map (Leaflet) next to the chat
- **Installable web app** (PWA) for iPhone/Android

## How it works

```
Browser (HTML/CSS/JS, Web Speech API, Leaflet)
        │  /api/chat, /api/sprich
        ▼
Flask backend (app.py)
        ├── Google Gemini  ── function calling ──►  werkzeuge.py  (tools: prices, weather, search, …)
        ├── nachrichten.py  (RSS news from 15 sources)
        └── stimme.py       (text-to-speech)
```

## Engineering details I cared about

- **No secrets in code** – all keys come from environment variables (`.env` locally, dashboard on Render)
- **Login protection** – access code with constant-time comparison (`hmac.compare_digest`), secure session cookies
- **SSRF protection** – the page reader refuses internal addresses (localhost, private networks)
- **Resilience** – fallback models when the main model is overloaded, fallback key when a budget limit is reached, timeouts on every external call
- **Honesty rules** – the assistant must name its sources and must not invent prices or news from memory

## Security

Jarvis is a private assistant on a public URL, so I built protection into the code itself (`sicherheit.py`, `app.py`):

- **Password login with brute-force lockout** – after 5 failed attempts per IP, login is blocked for 15 minutes (HTTP 429).
- **Constant-time password check** – `hmac.compare_digest` prevents timing attacks.
- **Session fixation protection** – the session is cleared and recreated on every successful login.
- **Rate limiting** – chat (20/min) and speech (40/min) per IP, to stop abuse and API-cost spikes.
- **Input validation** – chat history is checked for type, allowed roles, max. 40 messages and max. 4,000 characters per message; anything else gets HTTP 400.
- **Security headers** – `X-Content-Type-Options`, `X-Frame-Options: DENY` (no clickjacking), `Referrer-Policy`, `Permissions-Policy` (microphone only), plus HSTS in production.
- **No information leaks** – errors return generic messages; stack traces and API details stay in the server log.
- **SSRF guard** – the page-reading tool only fetches public http(s) URLs, never internal addresses.
- **Secrets only via environment variables** – no keys in the code; `.env` is git-ignored, `.env.example` documents what is needed.

The security logic is covered by unit tests:

```bash
python -m unittest discover tests
```

## Tech stack

Python · Flask · Google Gemini API (`google-genai`) · feedparser · edge-tts · Gunicorn · HTML/CSS/JavaScript · Leaflet · Render

## Run it locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then add your own GEMINI_API_KEY
flask --app app run
```

Open `http://127.0.0.1:5000` in the browser.

## Deploy

`render.yaml` contains the blueprint for [Render](https://render.com). Set `GEMINI_API_KEY` and `JARVIS_PASSWORT` in the Render dashboard – never in the code.

## About

Built by **Mirko Strauss** – Junior Software Engineer (Python & AI), 15 years in retail.
[LinkedIn](https://www.linkedin.com/in/mirko-strauss-dev) · [Portfolio](https://mirko-strauss.github.io)
