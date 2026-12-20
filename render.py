#!/usr/bin/env python3
"""Rendert ein 758x1024-Graustufenbild (Kindle Paperwhite 1) mit Wetter,
Tagesverlauf, Vorschau, Mondphase und den naechsten Schulferien.

Aufruf:
    python render.py --out site          # echte Daten von Open-Meteo
    python render.py --demo --out demo   # Testdaten, kein Netzwerk noetig
"""
import argparse
import csv
import io
import json
import math
import os
import re
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw, ImageFont

W, H = 758, 1024
PLACE = os.environ.get("DASH_PLACE", "Nellingen")
LAT = float(os.environ.get("DASH_LAT", "48.5419"))
LON = float(os.environ.get("DASH_LON", "9.7914"))
TZ = ZoneInfo("Europe/Berlin")
ROTATE = int(os.environ.get("DASH_ROTATE", "0"))

BASE = os.path.dirname(os.path.abspath(__file__))
WD_SHORT = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
WASTE_ORDER = ["Restmüll", "Bio", "Gelber Sack", "Blaue Tonne"]
WEEKDAYS = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
MONTHS = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
          "September", "Oktober", "November", "Dezember"]

# WMO-Wettercode -> (Text, Symbol)
WMO = {
    0: ("Klar", "sun"), 1: ("Überwiegend klar", "suncloud"), 2: ("Teils bewölkt", "suncloud"),
    3: ("Bedeckt", "cloud"), 45: ("Nebel", "fog"), 48: ("Reifnebel", "fog"),
    51: ("Leichter Nieselregen", "drizzle"), 53: ("Nieselregen", "drizzle"),
    55: ("Starker Nieselregen", "drizzle"), 56: ("Gefrierender Nieselregen", "drizzle"),
    57: ("Gefrierender Nieselregen", "drizzle"), 61: ("Leichter Regen", "rain"),
    63: ("Regen", "rain"), 65: ("Starkregen", "rain"), 66: ("Gefrierender Regen", "rain"),
    67: ("Gefrierender Regen", "rain"), 71: ("Leichter Schnee", "snow"), 73: ("Schnee", "snow"),
    75: ("Starker Schnee", "snow"), 77: ("Schneegriesel", "snow"), 80: ("Regenschauer", "rain"),
    81: ("Regenschauer", "rain"), 82: ("Heftige Schauer", "rain"), 85: ("Schneeschauer", "snow"),
    86: ("Schneeschauer", "snow"), 95: ("Gewitter", "thunder"), 96: ("Gewitter mit Hagel", "thunder"),
    99: ("Gewitter mit Hagel", "thunder"),
}


# ----------------------------------------------------------------- Daten ---
def fetch_weather():
    params = {
        "latitude": LAT, "longitude": LON, "timezone": "Europe/Berlin", "forecast_days": 4,
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,"
                   "wind_speed_10m,is_day",
        "hourly": "temperature_2m,precipitation_probability",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,"
                 "sunrise,sunset,uv_index_max",
    }
    url = "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(params)
    last = None
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "kindle-dashboard"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"Open-Meteo nicht erreichbar: {last}")


def demo_weather(today_override=None):
    now = datetime.now(TZ).replace(minute=0, second=0, microsecond=0)
    if today_override:
        now = now.replace(year=today_override.year, month=today_override.month, day=today_override.day)
    today = now.date()
    hours, temps, pops = [], [], []
    for h in range(24 * 4):
        t = datetime(today.year, today.month, today.day, tzinfo=TZ) + timedelta(hours=h)
        hours.append(t.strftime("%Y-%m-%dT%H:%M"))
        temps.append(round(2 + 5 * math.sin((h % 24 - 9) / 24 * 2 * math.pi) - 0.5 * (h // 24), 1))
        pops.append(max(0, min(100, int(40 + 50 * math.sin(h / 5)))))
    days = [(today + timedelta(days=i)).isoformat() for i in range(4)]
    return {
        "current": {"time": now.strftime("%Y-%m-%dT%H:%M"), "temperature_2m": 3.4,
                    "apparent_temperature": -0.6, "relative_humidity_2m": 86,
                    "weather_code": 3, "wind_speed_10m": 14.2, "is_day": 1},
        "hourly": {"time": hours, "temperature_2m": temps, "precipitation_probability": pops},
        "daily": {"time": days, "weather_code": [3, 61, 71, 2],
                  "temperature_2m_max": [6.8, 5.1, 0.9, 3.2],
                  "temperature_2m_min": [-1.2, 1.4, -3.6, -2.0],
                  "precipitation_probability_max": [55, 80, 40, 10],
                  "sunrise": [d + "T08:09" for d in days], "sunset": [d + "T16:30" for d in days],
                  "uv_index_max": [0.9, 0.7, 0.8, 1.1]},
    }


def pick_quote(day_ordinal):
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "quotes.json")
    with open(path, encoding="utf-8") as f:
        quotes = json.load(f)
    return quotes[day_ordinal % len(quotes)]


BW_FALLBACK_HOLIDAYS = [
    ("2026-12-23", "2027-01-09", "Weihnachtsferien"),
    ("2027-03-30", "2027-04-03", "Osterferien"),
    ("2027-05-18", "2027-05-29", "Pfingstferien"),
    ("2027-07-29", "2027-09-11", "Sommerferien"),
    ("2027-11-02", "2027-11-06", "Herbstferien"),
    ("2027-12-23", "2028-01-08", "Weihnachtsferien"),
    ("2028-04-18", "2028-04-22", "Osterferien"),
    ("2028-06-06", "2028-06-17", "Pfingstferien"),
    ("2028-07-27", "2028-09-09", "Sommerferien"),
    ("2028-10-30", "2028-11-03", "Herbstferien"),
]


def _fetch_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "kindle-dashboard"})
    with urllib.request.urlopen(req, timeout=20) as response:
        return json.load(response)


def next_bw_holidays(today):
    valid_from = today.isoformat()
    valid_to = (today + timedelta(days=400)).isoformat()
    periods = []

    try:
        url = (
            "https://openholidaysapi.org/SchoolHolidays?"
            + urllib.parse.urlencode({
                "countryIsoCode": "DE",
                "subdivisionCode": "DE-BW",
                "validFrom": valid_from,
                "validTo": valid_to,
            })
        )
        payload = _fetch_json(url)
        for item in payload:
            start = date.fromisoformat(item["startDate"])
            end = date.fromisoformat(item["endDate"])
            names = item.get("name", [])
            name = next((n["text"] for n in names if n.get("language") == "DE"), "")
            if start > today and "ferien" in name.lower():
                periods.append((start, end, name))
    except Exception:
        pass

    if not periods:
        for start_text, end_text, name in BW_FALLBACK_HOLIDAYS:
            start = date.fromisoformat(start_text)
            end = date.fromisoformat(end_text)
            if start > today:
                periods.append((start, end, name))

    if not periods:
        return None

    start, end, name = min(periods, key=lambda p: p[0])

    public_holidays = set()
    try:
        url = (
            "https://openholidaysapi.org/PublicHolidays?"
            + urllib.parse.urlencode({
                "countryIsoCode": "DE",
                "subdivisionCode": "DE-BW",
                "validFrom": today.isoformat(),
                "validTo": start.isoformat(),
            })
        )
        payload = _fetch_json(url)
        public_holidays = {
            date.fromisoformat(item["startDate"])
            for item in payload
            if item.get("startDate")
        }
    except Exception:
        pass

    calendar_days = (start - today).days
    school_days = 0
    day = today + timedelta(days=1)
    while day < start:
        if day.weekday() < 5 and day not in public_holidays:
            school_days += 1
        day += timedelta(days=1)

    return start, end, name, calendar_days, school_days


def moon_phase(dt):
    """Mondalter 0..1 (0 = Neumond) und beleuchteter Anteil."""
    jd = dt.timestamp() / 86400.0 + 2440587.5
    age = ((jd - 2451550.1) / 29.530588853) % 1.0
    illum = (1 - math.cos(2 * math.pi * age)) / 2
    if age < 0.03 or age >= 0.97:
        name = "Neumond"
    elif age < 0.22:
        name = "Zunehmende Sichel"
    elif age < 0.28:
        name = "Erstes Viertel"
    elif age < 0.47:
        name = "Zunehmender Mond"
    elif age < 0.53:
        name = "Vollmond"
    elif age < 0.72:
        name = "Abnehmender Mond"
    elif age < 0.78:
        name = "Letztes Viertel"
    else:
        name = "Abnehmende Sichel"
    return name, illum


def waste_key(name):
    n = name.lower()
    if "rest" in n:
        return "Restmüll"
    if "bio" in n:
        return "Bio"
    if "gelb" in n:
        return "Gelber Sack"
    if "blau" in n or "papier" in n:
        return "Blaue Tonne"
    return None


def load_waste():
    """Liest alle CSV-Dateien aus data/ (Spalten: Wochentag;Datum;Abfallart)."""
    result = {k: [] for k in WASTE_ORDER}
    # CSV-Dateien aus dem Ordner data/ und notfalls direkt aus dem Hauptordner
    paths = []
    for folder in (os.path.join(BASE, "data"), BASE):
        if os.path.isdir(folder):
            for name in sorted(os.listdir(folder)):
                if name.lower().endswith(".csv"):
                    paths.append(os.path.join(folder, name))
    for path in paths:
        raw = open(path, "rb").read()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252")
        for row in csv.reader(io.StringIO(text), delimiter=";"):
            if len(row) < 3:
                continue
            key = waste_key(row[2])
            try:
                d = datetime.strptime(row[1].strip(), "%d.%m.%Y").date()
            except ValueError:
                continue
            if key:
                result[key].append(d)
    return {k: sorted(set(v)) for k, v in result.items()}


def next_pickups(waste, today):
    """Pro Tonne: (naechster Termin oder None, unsicher?). Unsicher = es gibt keine
    aelteren Daten, der Kalender des laufenden Jahres fehlt vermutlich."""
    out = {}
    for key in WASTE_ORDER:
        dates = waste.get(key, [])
        upcoming = [d for d in dates if d >= today]
        has_past = any(d < today for d in dates)
        out[key] = (upcoming[0] if upcoming else None, bool(upcoming) and not has_past)
    return out


# --------------------------------------------------------------- Zeichnen ---
FONT_DIRS = ["/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/dejavu",
             "/usr/share/fonts/TTF", "/Library/Fonts", "C:/Windows/Fonts"]


def font(name, size):
    for d in FONT_DIRS:
        p = os.path.join(d, name)
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def sans(size):
    return font("DejaVuSans.ttf", size)


def bold(size):
    return font("DejaVuSans-Bold.ttf", size)


def serif(size):
    return font("DejaVuSerif.ttf", size)


def fmt_t(v):
    r = int(round(v))
    return f"{r}°".replace("-", "−")


def wrap(d, text, f, max_w):
    lines, cur = [], ""
    for word in text.split():
        trial = (cur + " " + word).strip()
        if d.textlength(trial, font=f) <= max_w:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def cloud(d, cx, cy, s, ow=4):
    """Wolke mit schwarzem Rand und weisser Fuellung."""
    def shapes(grow):
        g = grow
        d.ellipse([cx - 0.85 * s - g, cy - 0.30 * s - g, cx - 0.05 * s + g, cy + 0.50 * s + g], fill=fill)
        d.ellipse([cx - 0.50 * s - g, cy - 0.75 * s - g, cx + 0.50 * s + g, cy + 0.25 * s + g], fill=fill)
        d.ellipse([cx + 0.00 * s - g, cy - 0.35 * s - g, cx + 0.85 * s + g, cy + 0.50 * s + g], fill=fill)
        d.rectangle([cx - 0.45 * s, cy + 0.05 * s, cx + 0.45 * s, cy + 0.50 * s + g], fill=fill)
    fill = 0
    shapes(ow)
    fill = 255
    shapes(0)


def sun(d, cx, cy, s, ow=5):
    r = 0.42 * s
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=0, width=ow, fill=255)
    for i in range(8):
        a = i * math.pi / 4
        x1, y1 = cx + math.cos(a) * (r + 0.18 * s), cy + math.sin(a) * (r + 0.18 * s)
        x2, y2 = cx + math.cos(a) * (r + 0.46 * s), cy + math.sin(a) * (r + 0.46 * s)
        d.line([x1, y1, x2, y2], fill=0, width=ow)


def moon(d, cx, cy, s):
    r = 0.55 * s
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=0)
    d.ellipse([cx - r * 0.35, cy - r * 1.05, cx + r * 1.45, cy + r * 0.95], fill=255)


def draw_icon(d, kind, cx, cy, s, night=False):
    lw = max(3, int(s / 14))
    if kind == "sun":
        (moon if night else sun)(d, cx, cy, s)
    elif kind == "suncloud":
        (moon if night else sun)(d, cx - 0.35 * s, cy - 0.35 * s, s * 0.7)
        cloud(d, cx + 0.12 * s, cy + 0.15 * s, s * 0.85, ow=lw)
    elif kind == "cloud":
        cloud(d, cx, cy, s, ow=lw + 1)
    elif kind in ("rain", "drizzle"):
        cloud(d, cx, cy - 0.25 * s, s * 0.9, ow=lw)
        n = 3 if kind == "rain" else 4
        for i in range(n):
            x = cx - 0.5 * s + i * (1.0 * s / (n - 1))
            y1 = cy + (0.45 if kind == "rain" else 0.5) * s
            ln = 0.4 * s if kind == "rain" else 0.2 * s
            d.line([x, y1, x - 0.15 * s, y1 + ln], fill=0, width=lw + 1)
    elif kind == "snow":
        cloud(d, cx, cy - 0.25 * s, s * 0.9, ow=lw)
        for i in range(3):
            x = cx - 0.5 * s + i * 0.5 * s
            y = cy + 0.6 * s
            r = 0.08 * s
            d.ellipse([x - r, y - r, x + r, y + r], fill=0)
            d.line([x, y - 0.17 * s, x, y + 0.17 * s], fill=0, width=lw - 1)
            d.line([x - 0.15 * s, y, x + 0.15 * s, y], fill=0, width=lw - 1)
    elif kind == "thunder":
        cloud(d, cx, cy - 0.25 * s, s * 0.9, ow=lw)
        bolt = [(cx + 0.05 * s, cy + 0.25 * s), (cx - 0.25 * s, cy + 0.75 * s), (cx, cy + 0.75 * s),
                (cx - 0.1 * s, cy + 1.2 * s), (cx + 0.3 * s, cy + 0.6 * s), (cx + 0.05 * s, cy + 0.6 * s),
                (cx + 0.25 * s, cy + 0.25 * s)]
        d.polygon(bolt, fill=0)
    elif kind == "fog":
        for i in range(4):
            y = cy - 0.45 * s + i * 0.3 * s
            x0 = cx - 0.8 * s + (0.15 * s if i % 2 else 0)
            d.line([x0, y, x0 + 1.4 * s, y], fill=0, width=lw + 1)
    else:
        cloud(d, cx, cy, s, ow=lw)


def dashed_vline(d, x, y0, y1, dash=6, gap=5, fill=0, width=2):
    y = y0
    while y < y1:
        d.line([x, y, x, min(y + dash, y1)], fill=fill, width=width)
        y += dash + gap


def hhmm(iso):
    return iso[11:16]


# ------------------------------------------------------------------ Bild ---
def render(data, quote, waste=None, today_override=None):
    img = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(img)

    cur = data["current"]
    daily = data["daily"]
    hourly = data["hourly"]
    today = datetime.strptime(daily["time"][0], "%Y-%m-%d")
    kw = today.isocalendar()[1]
    night = cur.get("is_day", 1) == 0

    # --- Kopf ---------------------------------------------------------------
    d.text((36, 12), WEEKDAYS[today.weekday()], font=bold(54), fill=0, anchor="la")
    d.text((38, 78), f"{today.day}. {MONTHS[today.month - 1]} {today.year}  ·  KW {kw}",
           font=sans(24), fill=0, anchor="la")
    moon_name, illum = moon_phase(datetime.now(TZ))
    d.text((W - 36, 18), f"Sonne  {hhmm(daily['sunrise'][0])} – {hhmm(daily['sunset'][0])}",
           font=sans(22), fill=0, anchor="ra")
    d.text((W - 36, 50), f"{moon_name} ({int(round(illum * 100))} %)", font=sans(20), fill=60, anchor="ra")
    d.text((W - 36, 80), f"UV max. {daily['uv_index_max'][0]:.0f}", font=sans(20), fill=60, anchor="ra")
    d.line([36, 116, W - 36, 116], fill=0, width=3)

    # --- Aktuell ------------------------------------------------------------
    text, kind = WMO.get(cur["weather_code"], ("", "cloud"))
    draw_icon(d, kind, 150, 210, 70, night=night)
    d.text((290, 120), fmt_t(cur["temperature_2m"]), font=bold(120), fill=0, anchor="la")
    d.text((292, 248), text, font=bold(32), fill=0, anchor="la")
    d.text((W / 2, 296),
           f"{PLACE}   ·   Gefühlt {fmt_t(cur['apparent_temperature'])}   ·   "
           f"Wind {cur['wind_speed_10m']:.0f} km/h   ·   {cur['relative_humidity_2m']:.0f} % Feuchte",
           font=sans(20), fill=0, anchor="ma")

    # --- Tagesverlauf -------------------------------------------------------
    d.text((36, 334), "Heute", font=bold(24), fill=0, anchor="la")
    d.text((W - 36, 338), "Temperatur und Regenwahrscheinlichkeit", font=sans(18), fill=60, anchor="ra")
    cx0, cx1, cy0, cy1 = 60, W - 50, 396, 468
    temps = hourly["temperature_2m"][:24]
    pops = hourly["precipitation_probability"][:24]
    tmin, tmax = min(temps), max(temps)
    span = max(tmax - tmin, 4.0)
    lo, hi = tmin - span * 0.15, tmax + span * 0.15

    def px(h):
        return cx0 + (cx1 - cx0) * h / 23.0

    def py(t):
        return cy1 - (cy1 - cy0) * (t - lo) / (hi - lo)

    bw = (cx1 - cx0) / 23.0 * 0.7
    for h in range(24):
        p = pops[h] or 0
        if p > 0:
            top = cy1 - (cy1 - cy0) * 0.55 * p / 100.0
            d.rectangle([px(h) - bw / 2, top, px(h) + bw / 2, cy1], fill=205)
    d.line([cx0 - 10, cy1, cx1 + 10, cy1], fill=0, width=2)
    pts = [(px(h), py(t)) for h, t in enumerate(temps)]
    d.line(pts, fill=0, width=4, joint="curve")
    imax, imin = temps.index(tmax), temps.index(tmin)
    for i, above in ((imax, True), (imin, False)):
        x, y = pts[i]
        d.ellipse([x - 5, y - 5, x + 5, y + 5], fill=0)
        d.text((x, y - 9 if above else y + 9), fmt_t(temps[i]), font=bold(20), fill=0,
               anchor="ms" if above else "ma")
    now_h = int(cur["time"][11:13]) + int(cur["time"][14:16]) / 60.0
    nx = px(min(now_h, 23))
    dashed_vline(d, nx, cy0 - 6, cy1)
    d.text((max(60, min(W - 60, nx)), cy0 - 10), "Stand " + cur["time"][11:16],
           font=sans(16), fill=0, anchor="ms")
    for h in (0, 6, 12, 18):
        d.text((px(h), cy1 + 5), f"{h:02d}", font=sans(16), fill=60, anchor="ma")
    d.text((px(23), cy1 + 5), "24", font=sans(16), fill=60, anchor="ma")
    pmax = max(pops) if pops else 0
    d.text((36, 496), f"Regenwahrscheinlichkeit heute bis {pmax} %", font=sans(18), fill=60, anchor="la")

    # --- Vorschau 3 Tage ----------------------------------------------------
    d.line([36, 526, W - 36, 526], fill=0, width=2)
    colw = (W - 72) / 3.0
    for i in range(3):
        idx = i + 1
        day = datetime.strptime(daily["time"][idx], "%Y-%m-%d")
        x = 36 + colw * i + colw / 2
        d.text((x, 534), WEEKDAYS[day.weekday()], font=bold(22), fill=0, anchor="ma")
        _, k = WMO.get(daily["weather_code"][idx], ("", "cloud"))
        draw_icon(d, k, x, 596, 34)
        d.text((x, 640), f"{fmt_t(daily['temperature_2m_min'][idx])}  /  {fmt_t(daily['temperature_2m_max'][idx])}",
               font=bold(24), fill=0, anchor="ma")
        d.text((x, 674), f"Regen {daily['precipitation_probability_max'][idx]} %", font=sans(18), fill=60,
               anchor="ma")
        if i:
            d.line([36 + colw * i, 536, 36 + colw * i, 700], fill=150, width=2)

    # --- Muellabfuhr --------------------------------------------------------
    d.line([36, 712, W - 36, 712], fill=0, width=2)
    d.text((36, 720), "Müllabfuhr", font=bold(22), fill=0, anchor="la")
    today_d = date(today.year, today.month, today.day)
    picks = next_pickups(waste or {}, today_d)
    any_uncertain = any(u for _, u in picks.values())
    if any_uncertain:
        d.text((W - 36, 724), "* Kalender des laufenden Jahres fehlt, Termin unsicher", font=sans(15),
               fill=90, anchor="ra")
    cw = (W - 72) / 4.0
    for i, key in enumerate(WASTE_ORDER):
        nxt, uncertain = picks[key]
        x0 = 36 + cw * i
        cx = x0 + cw / 2
        n = (nxt - today_d).days if nxt else None
        urgent = n is not None and n <= 1
        top, bot = 752, 862
        if urgent:
            d.rectangle([x0 + 4, top, x0 + cw - 4, bot], fill=0)
        fg = 255 if urgent else 0
        sub = 255 if urgent else 60
        d.text((cx, top + 8), key, font=bold(19), fill=fg, anchor="ma")
        if nxt:
            star = "*" if uncertain else ""
            d.text((cx, top + 38), f"{WD_SHORT[nxt.weekday()]} {nxt.day:02d}.{nxt.month:02d}.{star}",
                   font=bold(25), fill=fg, anchor="ma")
            when = "HEUTE" if n == 0 else "MORGEN" if n == 1 else f"in {n} Tagen"
            d.text((cx, top + 78), when, font=bold(20) if urgent else sans(19), fill=sub, anchor="ma")
        else:
            d.text((cx, top + 44), "keine Daten", font=sans(18), fill=sub, anchor="ma")
        if i:
            d.line([x0, top + 6, x0, bot - 6], fill=150, width=2)

    # --- Schulferien --------------------------------------------------------
    d.line([36, 878, W - 36, 878], fill=0, width=2)
    d.text((36, 890), "Nächste Schulferien", font=bold(22), fill=0, anchor="la")
    d.text((W - 36, 894), "Baden-Württemberg", font=sans(18), fill=60, anchor="ra")

    holidays = next_bw_holidays(today_d)
    if holidays:
        start, end, name, calendar_days, school_days = holidays
        d.text((36, 928), name, font=bold(26), fill=0, anchor="la")
        d.text((W - 36, 928),
               f"{start.day}.{start.month:02d}. – {end.day}.{end.month:02d}.{end.year}",
               font=bold(22), fill=0, anchor="ra")

        left_x = 216
        right_x = 542
        d.line([W / 2, 958, W / 2, 1002], fill=150, width=2)
        d.text((left_x, 954), str(calendar_days), font=bold(34), fill=0, anchor="ma")
        d.text((left_x, 990),
               "Kalendertag" if calendar_days == 1 else "Kalendertage",
               font=sans(18), fill=60, anchor="ma")
        d.text((right_x, 954), str(school_days), font=bold(34), fill=0, anchor="ma")
        d.text((right_x, 990),
               "Schultag" if school_days == 1 else "Schultage",
               font=sans(18), fill=60, anchor="ma")
    else:
        d.text((W / 2, 954), "Keine Ferientermine verfügbar", font=sans(22), fill=60, anchor="ma")

    stamp = datetime.now(TZ).strftime("%d.%m. %H:%M")
    d.text((W / 2, H - 6), f"Stand {stamp}  ·  Wetter: Open-Meteo", font=sans(14), fill=110, anchor="ms")

    if ROTATE:
        img = img.rotate(ROTATE, expand=True)
    return img


def safe_path(value):
    value = (value or "").strip()
    return value if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value) else "dash"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="site")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--today", help="Nur mit --demo: Datum fuer den Test (JJJJ-MM-TT)")
    args = ap.parse_args()

    override = datetime.strptime(args.today, "%Y-%m-%d").date() if args.today else None
    data = demo_weather(override) if args.demo else fetch_weather()
    today = datetime.strptime(data["daily"]["time"][0], "%Y-%m-%d")
    img = render(data, pick_quote(today.toordinal()), load_waste())

    sub = safe_path(os.environ.get("DASH_PATH", ""))
    folder = os.path.join(args.out, sub)
    os.makedirs(folder, exist_ok=True)
    img.save(os.path.join(folder, "dash.png"), optimize=True)
    page = ('<!doctype html><meta charset="utf-8"><meta name="robots" content="noindex,nofollow">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>Dashboard</title><img src="dash.png" style="max-width:100%">')
    with open(os.path.join(folder, "index.html"), "w", encoding="utf-8") as f:
        f.write(page)
    with open(os.path.join(args.out, "index.html"), "w", encoding="utf-8") as f:
        f.write('<!doctype html><meta charset="utf-8"><meta name="robots" content="noindex,nofollow">')
    print(f"Bild geschrieben: {os.path.join(folder, 'dash.png')}  ({img.size[0]}x{img.size[1]})")


if __name__ == "__main__":
    main()
