# Kindle-Dashboard

Erzeugt täglich ein 758×1024-Graustufenbild (Wetter für Nellingen, Tagesverlauf,
3-Tage-Vorschau, Mondphase, Zitat) und veröffentlicht es über GitHub Pages.

- Daten: Open-Meteo (kostenlos, ohne Schlüssel)
- Zitate: `quotes.json` (beliebig erweiterbar)
- Ort ändern: Umgebungsvariablen `DASH_LAT`, `DASH_LON`, `DASH_PLACE`
- Test ohne Netzwerk: `python render.py --demo --out demo`
