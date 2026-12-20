# Kindle-Dashboard

Erzeugt täglich ein 758×1024-Graustufenbild (Wetter für Nellingen, Tagesverlauf,
3-Tage-Vorschau, Mondphase, die nächsten Schulferien für Baden-Württemberg) und
veröffentlicht es über GitHub Pages.

- Daten: Open-Meteo (kostenlos, ohne Schlüssel)
- Schulferien: OpenHolidays API, mit eingebauter Datensicherung
- Ort ändern: Umgebungsvariablen `DASH_LAT`, `DASH_LON`, `DASH_PLACE`
- Test ohne Netzwerk: `python render.py --demo --out demo`
