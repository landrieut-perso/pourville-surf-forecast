#!/usr/bin/env python3
"""Fetch the Pourville forecast (Open-Meteo), write data/forecast.json, send ntfy alerts.

Run:  python scripts/update.py [--dry-run]
Env:  NTFY_TOPIC (push alerts), PAGE_URL (link in the alert). MOCK_DIR is for tests only.
"""
import json, math, os, re, sys, urllib.parse, urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TZ = ZoneInfo("Europe/Paris")
SPOT = (49.9227, 1.0331)   # Pourville beach: wind, rain, sunrise
SEA = (49.97, 1.03)        # offshore point: the wave model has no data on land
DAYS = 10
PAST = 2   # days of history kept so the page can scroll back
HOURS = {0: 10, 1: 15, 2: 21}                    # hour sampled for morning / afternoon / night
RAIN = {0: (6, 13), 1: (13, 19), 2: (19, 24)}    # hours summed for rain
TIDE_OFFSET = 5.0   # the page draws tides on a 0-10 m scale; the model gives height above mean sea level
OFFSHORE = 160      # wind blowing FROM this bearing is straight offshore at Pourville
PTS = "N NNE NE ENE E ESE SE SSE S SSW SW WSW W WNW NW NNW".split()


def compass(deg):
    return PTS[int((deg % 360) / 22.5 + .5) % 16]


def wind_state(deg):
    a = abs((deg - OFFSHORE + 180) % 360 - 180)
    return "off" if a <= 15 else "cross-off" if a <= 70 else "cross" if a <= 115 else "cross-on" if a <= 145 else "on"


def api(url, params):
    mock = os.environ.get("MOCK_DIR")
    if mock:
        return json.load(open(os.path.join(mock, "marine.json" if "marine" in url else "weather.json")))
    req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params), headers={"User-Agent": "pourville-surf-alerts"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def tide_extremes(times, vals):
    out = []
    for i in range(1, len(vals) - 1):
        a, b, c = vals[i - 1], vals[i], vals[i + 1]
        if None in (a, b, c):
            continue
        if (b > a and b >= c) or (b < a and b <= c):
            den = a - 2 * b + c
            off = 0.5 * (a - c) / den if den else 0
            h = b - (a - c) ** 2 / (8 * den) if den else b
            t = datetime.fromisoformat(times[i]) + timedelta(hours=off)
            out.append([t.strftime("%Y-%m-%dT%H:%M"), round(h + TIDE_OFFSET, 2)])
    return out


def build():
    today = datetime.now(TZ).date()
    marine = api("https://marine-api.open-meteo.com/v1/marine", {
        "latitude": SEA[0], "longitude": SEA[1], "timezone": "Europe/Paris",
        "hourly": "wave_height,wave_direction,wave_period,wave_peak_period,sea_level_height_msl,sea_surface_temperature",
        "past_days": PAST + 1, "forecast_days": DAYS + 2})
    wx = api("https://api.open-meteo.com/v1/forecast", {
        "latitude": SPOT[0], "longitude": SPOT[1], "timezone": "Europe/Paris", "wind_speed_unit": "kmh",
        "hourly": "wind_speed_10m,wind_direction_10m,precipitation", "daily": "sunrise,sunset",
        "past_days": PAST, "forecast_days": DAYS + 2})
    mh, wh = marine["hourly"], wx["hourly"]
    ser = lambda blk, k: dict(zip(blk["time"], blk[k]))
    H, P, PP, DR = (ser(mh, k) for k in ("wave_height", "wave_period", "wave_peak_period", "wave_direction"))
    WS, WD, PR = (ser(wh, k) for k in ("wind_speed_10m", "wind_direction_10m", "precipitation"))
    sun = dict(zip(wx["daily"]["time"], zip(wx["daily"]["sunrise"], wx["daily"]["sunset"])))
    days = []
    for n in range(-PAST, DAYS):
        d = (today + timedelta(days=n)).isoformat()
        slots, gap = [], None
        for i in range(3):
            k = f"{d}T{HOURS[i]:02d}:00"
            v = {"wave height": H.get(k), "wave period": PP.get(k) or P.get(k), "wave direction": DR.get(k),
                 "wind speed": WS.get(k), "wind direction": WD.get(k)}
            lack = [name for name, x in v.items() if x is None]
            if lack:
                if i < 2:                      # morning and afternoon are required
                    gap = (k, lack)
                    break
                slots.append(list(slots[1]))   # the night slot is not used for alerts: copy the afternoon
                continue
            h, per, dr, ws, wd = v.values()
            rain = sum(PR.get(f"{d}T{x:02d}:00") or 0 for x in range(*RAIN[i]))
            # energy: ~2 * height^2 * period^2 reproduces Surf-Forecast's kJ figures within ~10%
            slots.append([round(h, 1), compass(dr), round(per), round(2 * h * h * per * per),
                          round(ws), compass(wd), wind_state(wd), round(rain)])
        if gap and n < 0:   # missing history is simply skipped
            continue
        if gap:   # the models do not reach this far: keep the days we have instead of failing
            print(f"Forecast ends before {gap[0]} (no {', '.join(gap[1])}); keeping {len(days)} day(s)", file=sys.stderr)
            break
        if d not in sun:
            continue
        sr, ss = sun[d]
        days.append([d, sr[11:16], ss[11:16], slots])
    ahead = [x for x in days if x[0] >= today.isoformat()]
    if len(ahead) < 3:
        raise SystemExit(f"Only {len(ahead)} upcoming day(s) of forecast data available, not updating")
    sst = [v for v in mh.get("sea_surface_temperature", []) if v is not None]
    return {
        "generated": datetime.now(TZ).isoformat(timespec="minutes"),
        "source": "Open-Meteo marine and weather models",
        "sea": round(sum(sst[-48:]) / len(sst[-48:]), 1) if sst else None,
        "D": days,
        "T": tide_extremes(mh["time"], mh.get("sea_level_height_msl", [])),
    }


# ---- webcam recordings (Viewsurf keeps about two days of hourly recordings) ------------------
REC_PAGES = ["https://viewsurf.com/univers/surf/vue/12260-france-haute-normandie-pourville-panoramique-video"]
REC_KEEP = timedelta(days=3)


def parse_recordings(html, now):
    out = {}
    for m in re.finditer(r'<a\b[^>]*href=["\']([^"\']*/vue/12260-\d+-[^"\']*)["\'][^>]*>(.*?)</a>', html, re.S | re.I):
        t = re.search(r"(\d{1,2})/(\d{1,2})\s+(\d{1,2}):(\d{2})", re.sub(r"<[^>]+>", " ", m.group(2)))
        if not t:
            continue
        d, mo, h, mi = map(int, t.groups())
        try:
            dt = datetime(now.year, mo, d, h, mi)
            if dt > now.replace(tzinfo=None) + timedelta(days=2):
                dt = dt.replace(year=now.year - 1)
        except ValueError:
            continue
        out[dt.strftime("%Y-%m-%dT%H:%M")] = urllib.parse.urljoin("https://viewsurf.com/", m.group(1))
    return out


def recordings(old, now):
    """Best effort: a failure here never stops the forecast update. Old links are kept for 3 days."""
    found = {}
    try:
        mock = os.environ.get("MOCK_DIR")
        pages = [None] if mock else REC_PAGES + [x[1] for x in old[-1:]]
        for url in pages:
            try:
                if mock:
                    html = open(os.path.join(mock, "recordings.html"), encoding="utf-8").read()
                else:
                    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; pourville-surf-alerts)"})
                    html = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
                found = parse_recordings(html, now)
                if found:
                    break
            except Exception as e:
                print(f"Recordings: could not read {url}: {e}", file=sys.stderr)
    except Exception as e:
        print(f"Recordings skipped: {e}", file=sys.stderr)
    merged = {t: u for t, u in old}
    merged.update(found)
    cut = (now.replace(tzinfo=None) - REC_KEEP).strftime("%Y-%m-%dT%H:%M")
    print(f"Recordings: {len(found)} found, {len([t for t in merged if t >= cut])} kept", file=sys.stderr)
    return sorted([t, u] for t, u in merged.items() if t >= cut)


# ---- alert rules (same logic as the page) -------------------------------------------------
def tide_at(T, t):
    for (a, ha), (b, hb) in zip(T, T[1:]):
        if a <= t <= b:
            c = math.cos(math.pi * (t - a) / (b - a))
            return (1 + c) / 2 if ha > hb else (1 - c) / 2
    return .5


def evaluate(day, i, slot, T, R):
    d = datetime.fromisoformat(day[0]).replace(tzinfo=TZ)
    at = lambda hm: d.replace(hour=int(hm[:2]), minute=int(hm[3:]))
    sr, ss = at(day[1]) + timedelta(minutes=15), at(day[2]) - timedelta(minutes=10)
    s, e = (max(sr, at("09:00")), at("13:00")) if i == 0 else (at("13:00"), ss)
    best = cur = None
    t = s
    while t < e:
        if tide_at(T, t) * 100 <= R["tide"]:
            cur = [cur[0], min(t + timedelta(minutes=10), e)] if cur else [t, min(t + timedelta(minutes=10), e)]
        elif cur:
            best = cur if not best or cur[1] - cur[0] > best[1] - best[0] else best
            cur = None
        t += timedelta(minutes=10)
    if cur and (not best or cur[1] - cur[0] > best[1] - best[0]):
        best = cur
    if best and best[1] - best[0] < timedelta(minutes=30):
        best = None
    h, dr, per, kj, ws, wd, st, _ = slot
    allowed = {"strict": {"off", "cross-off", "glassy"}, "relaxed": {"off", "cross-off", "glassy", "cross"}, "any": None}[R["wind"]]
    checks = [R["minH"] <= h <= R["maxH"], per >= R["minP"], dr in R["dirs"], ws <= R["maxW"],
              allowed is None or st in allowed, best is not None, kj >= R["minE"]]
    fails = checks.count(False)
    return ("go" if fails == 0 else "maybe" if fails == 1 else "no"), e, best


def find_alerts(data, R, old_state, now):
    T = [(datetime.fromisoformat(t).replace(tzinfo=TZ), h) for t, h in data["T"]]
    alerts, state = [], {}
    for day in data["D"]:
        for i in (0, 1):
            slot = day[3][i]
            level, end, win = evaluate(day, i, slot, T, R)
            if end <= now or level not in R["notify"]:
                continue
            key = f"{day[0]}-{i}"
            state[key] = level
            if old_state.get(key) != level:
                when = datetime.fromisoformat(day[0]).strftime("%a %d %b") + (" afternoon" if i else " morning")
                span = f", {win[0]:%H:%M}-{win[1]:%H:%M}" if win else ""
                alerts.append((level, f"{when}{span} | {slot[0]} m {slot[1]} swell {slot[2]} s | wind {slot[4]} km/h {slot[5]}"))
    return alerts, state


def notify(topic, title, body):
    headers = {"Title": title, "Tags": "ocean"}
    if os.environ.get("PAGE_URL"):
        headers["Click"] = os.environ["PAGE_URL"]
    urllib.request.urlopen(urllib.request.Request("https://ntfy.sh/" + topic, data=body.encode(), headers=headers), timeout=20)


def main():
    dry = "--dry-run" in sys.argv
    data = build()
    R = json.load(open(os.path.join(ROOT, "rules.json")))
    sp = os.path.join(ROOT, "state.json")
    old = json.load(open(sp)) if os.path.exists(sp) else {}
    fp = os.path.join(ROOT, "data", "forecast.json")
    try:
        prev = json.load(open(fp)).get("R", []) if os.path.exists(fp) else []
    except Exception:
        prev = []
    data["R"] = recordings(prev, datetime.now(TZ))
    alerts, state = find_alerts(data, R, old, datetime.now(TZ))
    for level, line in alerts:
        print("ALERT", level, line)
    if not dry:
        os.makedirs(os.path.join(ROOT, "data"), exist_ok=True)
        json.dump(data, open(os.path.join(ROOT, "data", "forecast.json"), "w"), separators=(",", ":"))
        json.dump(state, open(sp, "w"), indent=1)
        topic = os.environ.get("NTFY_TOPIC")
        if topic and alerts:
            notify(topic, "Pourville: good surf window" if len(alerts) == 1 else f"Pourville: {len(alerts)} surf windows",
                   "\n".join(a[1] for a in alerts))


if __name__ == "__main__":
    main()
