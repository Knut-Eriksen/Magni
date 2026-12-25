"""Made-up Garmin and Hevy replies in their real formats, so the demo runs the same code as the real thing."""
import math, struct
from datetime import date, datetime, timedelta, timezone

import magni

LIFTS = {"Bench Press (Barbell)": ("chest", 84, 91), "Squat (Barbell)": ("quadriceps", 112, 125),
         "Deadlift (Barbell)": ("hamstrings", 138, 150), "Overhead Press (Barbell)": ("shoulders", 54, 57)}
EXTRA = {"Bent Over Row (Barbell)": ("upper_back", 70, 8), "Leg Press (Machine)": ("quadriceps", 160, 10),
         "Lat Pulldown (Cable)": ("lats", 60, 10), "Bicep Curl (Dumbbell)": ("biceps", 16, 10)}
IDS = {t: f"DEMO{i:04}" for i, t in enumerate([*LIFTS, *EXTRA, "Plank"])}
HRV = [52, 55, 54, 49, 51, 56, 57, 53, 50, 54, 55, 57, 56, 58]
SLEEP = [7.2, 6.9, 7.5, 7.0, 6.6, 7.3, 7.1, 6.8, 7.1, 6.2, 7.6, 7.9, 6.9, 7.4]


def fit_file(km, secs, hr):
    """A small but real FIT file: one point every 5 seconds."""
    data = struct.pack("<BBBHB", 0x40, 0, 0, 20, 6) + bytes([253, 4, 0x86, 5, 4, 0x86, 3, 1, 2, 2, 2, 0x84, 0, 4, 0x85, 1, 4, 0x85])
    for t in range(0, int(secs) + 1, 5):
        part, wave = t / secs, math.sin(t / 170)
        beat = hr * (.72 + .28 * min(1, t / 240)) + 9 * part + 4 * wave
        turn = part * 2 * math.pi  # a wobbly loop in the forest north of Oslo
        out = km / 7.4 * (1 + .22 * math.sin(3 * turn) + .1 * math.cos(5 * turn))
        place = [round(d * 2 ** 31 / 180) for d in (59.99 + out * math.sin(turn) / 111.2, 10.69 + out * math.cos(turn) / 55.6)]
        data += struct.pack("<BIIBHii", 0, 10 ** 9 + t, int(km * 1e5 * (part + .006 * wave * (1 - part))), int(beat), int((40 + 18 * math.sin(part * 7) + 500) * 5), *place)
    return struct.pack("<BBHI4s", 12, 32, 2100, len(data), b".FIT") + data + b"\0\0"


class Demo:
    def __init__(self, today):
        self.today, self.saved = today, []

    def sessions(self):
        first = self.today - timedelta(self.today.weekday() + 77)
        for w in range(12):
            for d, name in ((0, "Lower body"), (1, "Easy run"), (2, "Upper body"), (4, "Pull day"), (5, "Long run"), (6, "Bike ride")):
                day = first + timedelta(7 * w + d)
                if day < self.today and not (name == "Pull day" and w % 3 == 2) and not (name == "Bike ride" and w % 4):
                    yield w, day, name, [0, 4, -5, 7, 2, -3, 6, 1, -4, 5, 3, 0][w]

    def workouts(self):
        plans = {"Lower body": ["Squat (Barbell)", "Leg Press (Machine)", "Plank"], "Pull day": ["Deadlift (Barbell)", "Lat Pulldown (Cable)", "Bicep Curl (Dumbbell)"],
                 "Upper body": ["Bench Press (Barbell)", "Overhead Press (Barbell)", "Bent Over Row (Barbell)"]}
        for w, day, name, wave in self.sessions():
            if name not in plans:
                continue
            exercises = []
            for title in plans[name]:
                work = lambda kg, reps, secs=None, kind="normal": {"type": kind, "weight_kg": kg, "reps": reps, "duration_seconds": secs}
                if title in LIFTS:
                    _, lo, hi = LIFTS[title]
                    kg = round((lo + (hi - lo) * w / 11) / (1 + 4 / 30) / 1.25) * 1.25
                    sets = [work(kg / 2, 8, kind="warmup")] + [work(kg, 4)] * 4
                else:
                    sets = [work(None, None, 60)] * 3 if title == "Plank" else [work(*EXTRA[title][1:])] * 3
                exercises.append({"title": title, "exercise_template_id": IDS[title], "sets": sets})
            start = datetime(day.year, day.month, day.day, 17, 30).astimezone(timezone.utc)
            yield {"id": f"demo-{day}", "title": name, "start_time": start.isoformat(), "end_time": (start + timedelta(minutes=60 + wave)).isoformat(), "exercises": exercises}

    def activities(self):
        for w, day, name, wave in self.sessions():
            local = datetime(day.year, day.month, day.day, 17, 30)
            kind, km, mins, hr = {"Easy run": ("running", 6.2 + wave / 10, (6.2 + wave / 10) * (5.9 - w * .02), 138), "Long run": ("running", 10.4 + wave / 8, (10.4 + wave / 8) * (5.42 - w * .015), 146),
                                  "Bike ride": ("road_biking", 24, 62, 128)}.get(name, ("strength_training", 0, 58 + wave, 112))
            yield {"activityId": day.toordinal(), "activityName": name if km else "Strength", "activityType": {"typeKey": kind}, "startTimeLocal": local.strftime("%F %T"),
                   "startTimeGMT": local.astimezone(timezone.utc).strftime("%F %T"), "duration": mins * 60, "elapsedDuration": mins * 60, "distance": km * 1000, "averageHR": hr,
                   "maxHR": hr + 22, "elevationGain": km * 9, "calories": mins * 9, "aerobicTrainingEffect": 3.1, **{f"hrTimeInZone_{i + 1}": mins * 60 * z for i, z in enumerate((.2, .5, .2, .08, .02))},
                   **({"averageRunningCadenceInStepsPerMinute": 166, "avgStrideLength": 104, "avgGroundContactTime": 252, "avgVerticalRatio": 8.4, "fastestSplit_1000": mins / km * 57, "fastestSplit_5000": mins / km * 297, "fastestSplit_10000": mins / km * 598 if km >= 10 else None} if kind == "running" else {})}

    def file(self, path):
        a = next(a for a in self.activities() if str(a["activityId"]) == path.split("/")[-1])
        return fit_file(a["distance"] / 1000, a["duration"], a["averageHR"])

    def extra(self, path, **p):
        return self.get(path, **p)

    def nights(self, lo, hi):
        lo, hi = date.fromisoformat(str(lo)), date.fromisoformat(str(hi))
        for i in range((hi - lo).days + 1):
            back = (self.today - lo).days - i
            if 0 <= back < 28:
                yield str(lo + timedelta(i)), 13 - back % 14

    def get(self, path, **p):
        if "activities" in path:
            return list(self.activities())[p["start"]:p["start"] + p["limit"]]
        if "dailySleep" in path:
            return [{"calendarDate": d, "sleepTimeSeconds": SLEEP[i] * 3600, "deepSleepSeconds": SLEEP[i] * 650, "remSleepSeconds": SLEEP[i] * 800, "lightSleepSeconds": SLEEP[i] * 2150,
                     "awakeSleepSeconds": 900, "sleepScores": {"overall": {"value": 60 + round((SLEEP[i] - 6) * 14)}}} for d, i in self.nights(p["startDate"], p["endDate"])]
        if "hrv" in path:
            return {"hrvSummaries": [{"calendarDate": d, "lastNightAvg": HRV[i]} for d, i in self.nights(*path.split("/")[-2:])]}
        if "weight" in path:
            return {"dailyWeightSummaries": [{"summaryDate": str(self.today - timedelta(3 * i)), "latestWeight": {"weight": 79400 + 60 * i + i % 3 * 200}} for i in range(24)]}
        if "maxmet" in path:
            return [{"generic": {"calendarDate": str(self.today - timedelta(7 * i + 2)), "vo2MaxPreciseValue": round(48.6 - .22 * i + i % 3 * .3, 1)}, "cycling": None} for i in range(22)][::-1]
        if "Zones" in path:
            return [{"sport": "DEFAULT", "zone1Floor": 98, "zone2Floor": 117, "zone3Floor": 137, "zone4Floor": 156, "zone5Floor": 176, "maxHeartRateUsed": 195}]
        if "fitnessage" in path:
            return {"fitnessAge": 27.0}
        return {"data": [{"calendarDate": d, "stress": {"avgLevel": 22 + i * 7 % 26}, "movement": {"steps": {"value": 5200 + i * 1370 % 8000, "goal": 8000}},
                          "heartRate": {"restingValue": 51 + i % 3 - (i == 13)}, "bodyBattery": {"maxValue": 60 + i, "minValue": 14 + i % 9}}
                         for d, i in self.nights(p["startDate"], p["endDate"])]}

    def pages(self, path, field, size, **p):
        if field == "workouts":
            return list(self.workouts())[::-1]
        if field == "events":
            return []
        info = {**{t: v[0] for t, v in {**LIFTS, **EXTRA}.items()}, "Plank": "abdominals"}
        return [{"id": IDS[t], "title": t, "type": "duration" if t == "Plank" else "weight_reps", "primary_muscle_group": m} for t, m in info.items()]

    def post(self, path, body):
        self.saved.append(body)


def app(today=None):
    day = today or date.today()
    a = magni.App(magni.Store(":memory:"), demo=Demo(day), today=lambda: day)
    a.sync()
    for g in ({"kind": "lift", "exercise": "Bench Press (Barbell)", "to": 100, "by": str(day + timedelta(160))},
              {"kind": "run", "km": 10, "to": 3000, "by": str(day + timedelta(67))}, {"kind": "weekly", "to": 4}):
        a.goal(g)
    pick = lambda t, sets, reps, kg, note: {"exercise": t, "sets": sets, "reps": reps, "seconds": None, "weight_kg": kg, "rest_seconds": 150, "note": note}
    state = magni.build(a.store, day)
    session = magni.check_session({"title": "Upper body, heavy bench", "minutes": 60, "why": "Your HRV and sleep are both good, and bench is the lift your goal depends on.", "exercises": [
        pick("Bench Press (Barbell)", 4, 4, 82.5, "Stop one rep before failure."), pick("Overhead Press (Barbell)", 3, 6, 47.5, ""), pick("Bent Over Row (Barbell)", 3, 8, 70, "")]},
        list(IDS), state)
    a.note({"text": "I can't train on Thursdays."})
    with a.store.tx():
        monday = day - timedelta(day.weekday())
        for w in (-2, -1, 0, 1):
            for d, sport, title, minutes in ((0, "Strength", "Lower body", 60), (1, "Run", "Easy run", 40), (2, "Strength", "Upper body", 60), (4, "Strength", "Pull day", 55), (5, "Run", "Long run", 65)):
                on = monday + timedelta(7 * w + d)
                a.store.put("planned", {"id": f"p{on}", "date": str(on), "sport": sport, "title": title, "minutes": minutes, "by": "Mimir"})
    a.store.set("plan", {"id": "demo", "date": str(day), "status": "new", "session": session})
    return a
