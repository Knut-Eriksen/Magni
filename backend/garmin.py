"""Everything that talks to Garmin: fetching data, reading recordings, and sending runs to the watch."""
import io, json, math, sys, time, zipfile
import urllib.error, urllib.parse, urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from store import Problem, WATCH_LOGIN


# ---------- talking to Garmin ----------
class HttpFail(Exception):
    def __init__(self, status):
        super().__init__(status)
        self.status = status


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):  # a redirect would carry the key to another address
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def http(method, url, headers, body=None):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Accept": "application/json", "User-Agent": "magni/1.0", **headers}
    if data is not None:
        headers["Content-Type"] = "application/json"
    try:
        with OPENER.open(urllib.request.Request(url, data, headers, method=method), timeout=30) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        raise HttpFail(e.code) from None


class Garmin:
    def __init__(self, key, base="https://personal.connectapi.garmin.com"):
        self.key, self.base, self.token = key, base, None
        self.pause = 3

    def get(self, path, **params):
        text = self.file(path + ("?" + urllib.parse.urlencode(params) if params else ""))
        return json.loads(text) if text.strip() else None

    def extra(self, path, **params):
        """For nice-to-haves: not every watch or account has them, and that mustn't stop the rest."""
        try:
            return self.get(path, **params)
        except HttpFail as e:
            if e.status in (400, 403, 404):
                return None
            raise

    def file(self, path):
        url = self.base + path
        for attempt in (0, 1, 2):
            try:
                if not self.token:
                    self.token = http("POST", self.base + "/personalapitoken-service/personal-api/personal-api-key/token",
                                      {"Authorization": f"ApiKey {self.key}", "Accept": "*/*"}).decode().strip()
                return http("GET", url, {"Authorization": f"Bearer {self.token}", "Accept": "*/*"})
            except HttpFail as e:
                had, self.token = self.token, None if e.status == 401 else self.token  # tokens last 24 h
                busy = e.status in (502, 503, 504)  # Garmin is now and then briefly unavailable
                if attempt == 2 or not (busy or e.status == 401 and had and not attempt):
                    raise
                if busy:
                    time.sleep(self.pause)


def explain(name, e):
    if isinstance(e, HttpFail):
        if e.status in (401, 403):
            return f"{name} didn't accept the key. It may be mistyped or expired."
        if e.status == 429:
            return f"{name} says too many requests. Wait a few minutes and try again."
        return f"{name} answered with error {e.status}. Your saved history is still here."
    if isinstance(e, OSError):
        return f"Couldn't reach {name}. Check your internet connection."
    return f"{name} sent something Magni didn't understand ({type(e).__name__})."


# ---------- sync ----------
def when(text, naive=timezone.utc):
    d = datetime.fromisoformat(text)
    return d if d.tzinfo else d.replace(tzinfo=naive)


SPORTS = (("running", "Run"), ("strength", "Strength"), ("hik", "Hike"), ("walk", "Walk"), ("cycling", "Bike"), ("biking", "Bike"), ("ride", "Bike"), ("swim", "Swim"),
          ("resort", "Slalom"), ("ski", "Ski"), ("yoga", "Mobility"), ("pilates", "Mobility"))


def garmin_item(a):
    """Keep only what the page uses. Location and profile details are dropped here."""
    kind = ((a.get("activityType") or {}).get("typeKey") or "other").lower()
    start = when(a["startTimeGMT"])
    secs = a.get("duration") or 0
    # The Forerunner 165 has no ski profiles, so copies of "Other" named Cross-country and Slalom stand in. Only those names count: "ski" would also match Skien
    if kind == "other":
        name = (a.get("activityName") or "").lower().replace(" ", "-")
        kind = "cross_country_skiing" if "cross-country" in name else "resort_skiing" if "slalom" in name else kind
    if "resort" in kind:  # the lift did the climbing, and much of the distance
        a = {**a, "distance": 0, "elevationGain": None}
    return {"id": a["activityId"], "date": a["startTimeLocal"][:10], "at": a["startTimeLocal"][11:16],
            "type": "run" if "running" in kind else "lift" if kind == "strength_training" else "other",
            "name": a.get("activityName") or kind.replace("_", " ").capitalize(),
            "start": start.timestamp(), "end": start.timestamp() + max(secs, a.get("elapsedDuration") or 0), "secs": secs,
            "km": (a.get("distance") or 0) / 1000, "hr": a.get("averageHR"), "sport": next((n for k, n in SPORTS if k in kind), "Other"),
            "zones": [a.get(f"hrTimeInZone_{i}") or 0 for i in range(1, 6)],
            **{k: a.get(v) for k, v in {"max": "maxHR", "kcal": "calories", "up": "elevationGain", "cadence": "averageRunningCadenceInStepsPerMinute", "stride": "avgStrideLength",
                                        "ground": "avgGroundContactTime", "bounce": "avgVerticalRatio", "effect": "aerobicTrainingEffect"}.items()},
            "best": {str(km): a.get(f"fastestSplit_{m}") for km, m in ((1, 1000), (5, 5000), (10, 10000), (21.0975, 21098), (42.195, 42195))}}


SHAPE = 3  # raise this when more is saved per day or workout: the next sync then fetches everything again


def sync_garmin(store, api, today):
    last = store.get("garmin_day") if store.get("garmin_shape") == SHAPE else None
    if last:  # a watch can upload weeks late, so go back to the last day that has anything, and a week more
        last = min(last, store.newest("day") or last)
    first = date.fromisoformat(last) - timedelta(7) if last else today - timedelta(364)
    since = first if last else date(2010, 1, 1)  # every workout ever, for records; a year is enough for the daily numbers
    activities, start = [], 0
    while True:
        page = api.get("/activitylist-service/activities/search/activities", start=start, limit=99, startDate=since, endDate=today) or []
        activities += page
        start += 99
        if len(page) < 99:
            break
    days = defaultdict(dict)
    lo = first
    while lo <= today:  # Garmin allows at most 31 nights per request
        hi = min(lo + timedelta(27), today)
        for s in api.get("/sleep-service/sleep/dailySleepSummariesByDate", startDate=lo, endDate=hi) or []:
            if s.get("sleepTimeSeconds"):
                days[s["calendarDate"]].update({"sleep": s["sleepTimeSeconds"] / 3600, "score": ((s.get("sleepScores") or {}).get("overall") or {}).get("value"),
                                                **{k: (s.get(f"{v}SleepSeconds") or 0) / 3600 for k, v in (("deep", "deep"), ("rem", "rem"), ("light", "light"), ("awake", "awake"))}})
        for h in (api.get(f"/hrv-service/hrv/daily/{lo}/{hi}") or {}).get("hrvSummaries") or []:
            if h.get("lastNightAvg"):
                days[h["calendarDate"]]["hrv"] = h["lastNightAvg"]
        lo = hi + timedelta(1)
    for s in (api.get("/usersummary-service/v2/dailysummaries", startDate=first, endDate=today) or {}).get("data") or []:
        part = lambda name: s.get(name) or {}
        steps = part("movement").get("steps") or {}
        for key, value in (("rhr", part("heartRate").get("restingValue")), ("battery", part("bodyBattery").get("maxValue")), ("low", part("bodyBattery").get("minValue")),
                           ("stress", part("stress").get("avgLevel")), ("steps", steps.get("value")), ("step_goal", steps.get("goal"))):
            if value and value > 0:
                days[s["calendarDate"]][key] = value
    weights = {w["summaryDate"]: round(w["latestWeight"]["weight"] / 1000, 1) for w in
               (api.extra(f"/weight-service/weight/range/{first}/{today}") or {}).get("dailyWeightSummaries") or [] if (w.get("latestWeight") or {}).get("weight")}
    # Garmin's own list, as on the watch. The figure on a single workout can differ, above all on walks. At most a year per request.
    vo2 = {v["calendarDate"]: v["vo2MaxPreciseValue"] for v in ((x.get("generic") or {}) for x in api.extra(f"/metrics-service/metrics/maxmet/daily/{today - timedelta(364)}/{today}") or []) if v.get("vo2MaxPreciseValue")}
    zones = next((z for z in api.extra("/biometric-service/heartRateZones/v2") or [] if z.get("sport") == "DEFAULT"), None)
    age = (api.extra(f"/fitnessage-service/fitnessage/v2/{today}") or {}).get("fitnessAge")
    # The level right now, or rather when the watch last sent it. The daily summary above only has the day's high and low.
    levels = [v for d in api.extra("/wellness-service/wellness/bodyBattery/reports/daily", startDate=today - timedelta(1), endDate=today) or [] for v in d.get("bodyBatteryValuesArray") or [] if v[1] is not None]
    items = [garmin_item(a) for a in activities]
    old = {d["id"]: d for d in store.since("day", first)}
    with store.tx() as db:  # all or nothing; replacing the window also drops activities deleted in Garmin
        db.execute("DELETE FROM garmin WHERE date>=?", (str(since),))
        for item in items:
            store.put("garmin", item)
        for d, v in days.items():
            store.put("day", {**old.get(d, {}), **v, "id": d, "date": d})
        store.set("weights", {**store.get("weights", {}), **weights})
        store.set("vo2", {**store.get("vo2", {}), **vo2})
        if zones:
            store.set("zones", [zones[f"zone{i}Floor"] for i in range(1, 6)] + [zones["maxHeartRateUsed"]])
        if age:
            store.set("fitness_age", round(age, 1))
        if levels:
            at, level = max(levels)
            store.set("battery", [at / 1000, level])
        store.set("garmin_day", str(today))
        store.set("garmin_shape", SHAPE)


# ---------- inside one workout: Garmin's original file, in its FIT format ----------
FIT = {253, 0, 1, 2, 3, 5, 78}  # time, latitude, longitude, altitude, heart rate, distance, finer altitude
NOWHERE = 2 ** 31 - 1  # what a watch writes before it has found itself


def read_fit(raw):
    if raw[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            info = next(i for i in z.infolist() if i.filename.lower().endswith(".fit"))
            assert info.file_size < 60_000_000
            raw = z.read(info)
    assert raw[8:12] == b".FIT"
    i, end, kinds, rows, clock = raw[0], raw[0] + int.from_bytes(raw[4:8], "little"), {}, [], 0
    while i < end:
        head = raw[i]
        i += 1
        short = head & 0x80  # a short header carries the time itself
        if not short and head & 0x40:  # describes the messages that follow
            order, n, more = "big" if raw[i + 1] else "little", raw[i + 4], 0
            number, i = int.from_bytes(raw[i + 2:i + 4], order), i + 5
            fields, i = [(raw[i + 3 * k], raw[i + 3 * k + 1]) for k in range(n)], i + 3 * n
            if head & 0x20:
                n = raw[i]
                more, i = sum(raw[i + 2 + 3 * k] for k in range(n)), i + 1 + 3 * n
            kinds[head & 15] = number, order, fields, more
            continue
        number, order, fields, more = kinds[head >> 5 & 3 if short else head & 15]
        got = {}
        for f, size in fields:
            if size in (1, 2, 4) and (f == 253 or number == 20 and f in FIT):
                v = int.from_bytes(raw[i:i + size], order)
                if v != 256 ** size - 1:  # all ones means "no value"
                    got[f] = v
            i += size
        i += more
        clock = clock + ((head & 31) - clock & 31) if short else got.get(253, clock)
        if number == 20:
            high = got.get(78, got.get(2))
            place = [(v ^ 1 << 31) - (1 << 31) for v in (got.get(0, NOWHERE), got.get(1, NOWHERE))]  # signed, unlike the rest
            rows.append((clock, got[5] / 100 if 5 in got else None, got.get(3), None if high is None else high / 5 - 500,
                         None if NOWHERE in place or not any(place) else tuple(round(v * 180 / 2 ** 31, 5) for v in place)))
    return rows


def hills(pts, fast):
    """Climbs and descents of at least 10 metres, measured before the recording is shortened. The 40 tallest, in the order they came."""
    line = [(i, p[3]) for i, p in enumerate(pts) if p[3] is not None]
    if not line:
        return []
    height, ends, way, top, low = lambda x: x[1], [], 0, line[0], line[0]
    for x in line:  # ponytail: a 10 m dip splits a hill in two; scale the limit with the hill if that proves wrong
        top, low = max(top, x, key=height), min(low, x, key=height)
        if way >= 0 and top[1] - x[1] >= 10:
            ends, way, low = [*ends, top], -1, x
        elif way <= 0 and x[1] - low[1] >= 10:
            ends, way, top = [*ends, low], 1, x
    ends.append(low if way < 0 else top)
    out = []
    for (i, a), (j, b) in zip(ends, ends[1:]):
        slack = max(2, abs(b - a) * .05)  # leave out the flat before and after
        i = next(k for k in range(j, i - 1, -1) if pts[k][3] is not None and abs(pts[k][3] - a) <= slack)
        j = next(k for k in range(i, j + 1) if pts[k][3] is not None and abs(pts[k][3] - b) <= slack)
        secs, far, beats = pts[j][0] - pts[i][0], pts[j][1] - pts[i][1], [p[2] for p in pts[i:j + 1] if p[2]]
        if secs > 0 and far >= 50:
            out.append({"way": "up" if b > a else "down", "at_minute": round(pts[i][0] / 60, 1), "at_km": round(pts[i][1] / 1000, 2), "minutes": round(secs / 60, 1), "length_m": round(far),
                        "height_m": round(abs(pts[j][3] - pts[i][3])), "average_kmh": round(far / secs * 3.6, 1), "top_kmh": round(max(fast[i:j + 1]) * 3.6, 1),
                        "heart_rate": round(sum(beats) / len(beats)) if beats else None})
    tall = sorted(out, key=lambda h: -h["height_m"])[:40]
    return [h for h in out if h in tall]


def track(rows):
    """Boil a recording down to about 240 points, kilometre splits, heart-rate drift, hills, top speed and a route of up to 1,200 places."""
    t, seen, pts, route = 0, None, [], []
    metres, high, fast, near = 0, None, [], []
    for clock, dist, hr, alt, place in rows:
        gap = 0 if seen is None else clock - seen
        t, seen = t + (gap if 0 < gap <= 30 else 0), clock  # ponytail: a silence over 30 s counts as a pause; read the file's timer events if that proves wrong
        metres, high = max(metres, dist or 0), alt if alt is not None else high
        pts.append((t, metres, hr, high))
        near = [*near, (t, metres)] if 0 <= gap <= 30 else [(t, metres)]
        while len(near) > 1 and t - near[1][0] >= 5:
            near.pop(0)
        fast.append((metres - near[0][1]) / (t - near[0][0]) if t - near[0][0] >= 5 else 0)  # over 5 seconds, because GPS jumps about
        if place:
            route.append([round(t), *place])
    route = route[:-1:math.ceil(len(route) / 1200)] + route[-1:] if len(route) >= 10 else []
    if len(pts) < 10 or not t:
        return {"points": [], "splits": [], "drift": None, "route": [], "hills": [], "top_kmh": None}
    mean = lambda v: sum(v) / len(v) if v else None
    beats = lambda part: mean([p[2] for p in part if p[2]])
    step, points, part = max(5, t / 240), [], [pts[0]]
    for p in pts[1:]:
        part.append(p)
        if p[0] - part[0][0] >= step:
            hr = beats(part)
            points.append([round(p[0]), round(p[1]), hr and round(hr), round((p[1] - part[0][1]) / (p[0] - part[0][0]), 2), p[3] and round(p[3], 1)])
            part = [p]
    splits, part = [], [pts[0]]
    for p in pts[1:]:
        part.append(p)
        if p[1] >= 1000 * (len(splits) + 1) or p is pts[-1]:
            far = p[1] - part[0][1]
            if far >= 100:
                hr = beats(part)
                splits.append({"km": round(far / 1000, 2), "pace": (p[0] - part[0][0]) / far * 1000, "hr": hr and round(hr),
                               "climb": None if p[3] is None or part[0][3] is None else round(p[3] - part[0][3])})
            part = [p]
    half = next(i for i, p in enumerate(pts) if p[0] >= t / 2)
    a, b = pts[:half + 1], pts[half:]
    worth = [(x[-1][1] - x[0][1]) / max(1, x[-1][0] - x[0][0]) / beats(x) if beats(x) else 0 for x in (a, b)]
    return {"points": points, "splits": splits, "route": route, "hills": hills(pts, fast), "top_kmh": round(max(fast) * 3.6, 1), "drift": round((worth[0] - worth[1]) / worth[0] * 100, 1) if all(worth) and t >= 1200 else None}


# ---------- runs on the watch ----------
def watch():
    """GARMIN_KEY can only read, so this uses the unofficial garminconnect package and its own login."""
    if not WATCH_LOGIN.exists():
        raise Problem("Log in to Garmin once before sending runs. The README shows how.")
    try:
        from garminconnect import Garmin as Connect
    except ImportError:
        raise Problem("The Garmin package is missing. Start Magni with Magni.command, which installs it.") from None
    garmin = Connect()
    garmin.login(str(WATCH_LOGIN))
    return garmin


def watch_problem(e):
    kind = type(e).__name__
    if "Authentication" in kind:
        return "The Garmin login for your watch no longer works. Log in again: the README shows how."
    if "TooManyRequests" in kind:
        return "Garmin says too many requests. Wait an hour and try again."
    return "Garmin didn't answer as expected, so some runs may be missing. Press the button again to finish."


def watch_login():
    """Typed in the terminal, never on the page."""
    from getpass import getpass
    from garminconnect import Garmin as Connect
    print("Log in to Garmin, so Magni can send runs to your watch. The password goes only to Garmin and isn't saved.")
    new = WATCH_LOGIN.with_name("new.json")  # a failed login must not cost you the old one
    try:
        Connect(input("Email: ").strip(), getpass("Password (hidden while you type): "), prompt_mfa=lambda: input("Code from Garmin: ").strip()).login(str(new))
        new.replace(WATCH_LOGIN)
    except Exception as e:
        new.unlink(missing_ok=True)
        sys.exit(f"That didn't work: {e}")
    print("Done. Reload Magni and press \"Send runs to watch\" on the Plan page.")


def as_sent(p):
    """What Garmin gets. If this changes, the run has to be sent again."""
    return [p["date"], p["title"], p.get("steps") or {"warm": 0, "run": p["minutes"], "walk": 0, "times": 1, "cool": 0}]


def garmin_workout(title, r):
    """Garmin numbers the steps straight through, also inside the repeat."""
    order = iter(range(1, 9))

    def step(number, kind, minutes, text, **more):
        return {"type": "ExecutableStepDTO", "stepOrder": next(order), "stepType": {"stepTypeId": number, "stepTypeKey": kind, "displayOrder": number}, "description": text,
                "endCondition": {"conditionTypeId": 2, "conditionTypeKey": "time", "displayOrder": 2, "displayable": True}, "endConditionValue": minutes * 60.0,
                "targetType": {"workoutTargetTypeId": 1, "workoutTargetTypeKey": "no.target", "displayOrder": 1}, **more}

    steps = [step(1, "warmup", r["warm"], "Walk")] if r["warm"] else []
    if r["times"] > 1:
        steps.append({"type": "RepeatGroupDTO", "stepOrder": next(order), "stepType": {"stepTypeId": 6, "stepTypeKey": "repeat", "displayOrder": 6}, "childStepId": 1,
                      "numberOfIterations": r["times"], "smartRepeat": False, "endConditionValue": float(r["times"]),
                      "endCondition": {"conditionTypeId": 7, "conditionTypeKey": "iterations", "displayOrder": 7, "displayable": False}})
    inside = {"childStepId": 1} if r["times"] > 1 else {}
    work = [step(3, "interval", r["run"], "Run", **inside)] + ([step(4, "recovery", r["walk"], "Walk", **inside)] if r["walk"] else [])
    if inside:
        steps[-1]["workoutSteps"] = work
    else:
        steps += work
    steps += [step(2, "cooldown", r["cool"], "Walk")] if r["cool"] else []
    sport = {"sportTypeId": 1, "sportTypeKey": "running", "displayOrder": 1}
    return {"workoutName": title, "sportType": sport, "estimatedDurationInSecs": (r["warm"] + r["times"] * (r["run"] + r["walk"]) + r["cool"]) * 60,
            "workoutSegments": [{"segmentOrder": 1, "sportType": sport, "workoutSteps": steps}]}
