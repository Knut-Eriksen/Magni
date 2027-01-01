"""The maths: readiness, fatigue, load, records and goals, and everything the page shows."""
import math, secrets, time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from muscles import CLIPS, exercises, shares
from places import named
from store import Problem

RACES = {5: "5K", 10: "10K", 21.0975: "Half marathon", 42.195: "Marathon"}


def epley(kg, reps):
    return kg if reps == 1 else kg * (1 + reps / 30)


def mmss(s):
    s = round(s)
    return f"{s // 3600}:{s % 3600 // 60:02}:{s % 60:02}" if s >= 3600 else f"{s // 60}:{s % 60:02}"


def same(a, b):
    shared = min(a["end"], b["end"]) - max(a["start"], b["start"])
    return shared > 0 and shared >= .5 * min(a["end"] - a["start"], b["end"] - b["start"])


def merge(garmin, hevy, own=()):
    """One gym visit counts once: Magni's sets before Hevy's, with Garmin's heart rate."""
    garmin = list(garmin)
    out = []
    for h in [{**m, "source": "Magni"} for m in own] + [{**h, "source": "Hevy"} for h in hevy if not any(same(h, m) for m in own)]:
        for g in [g for g in garmin if g["type"] != "run"]:
            if same(h, g):
                h["hr"], h["source"], h["gid"] = g["hr"], h["source"].split()[0] + " and Garmin", g.get("id")
                h.update({k: g[k] for k in ("zones", "max", "kcal", "effect") if g.get(k)})
                garmin.remove(g)
        out.append(h)
    return sorted(out + [{**g, "source": "Garmin", "gid": g.get("id")} for g in garmin], key=lambda s: s["start"])


def set_text(s):
    _, kg, reps, secs = s
    if reps:
        return f"{kg:g} kg × {reps}" if kg else f"{reps} reps"
    return mmss(secs) + " min" if secs else ""


def forecast(series, weeks_left):
    """Straight line through the weekly values. Returns the change by the goal date, or None with too little data."""
    pts = [(i, v) for i, v in enumerate(series) if v is not None]
    if len(pts) < 4:
        return None
    mx, my = (sum(c) / len(pts) for c in zip(*pts))
    return sum((x - mx) * (y - my) for x, y in pts) / sum((x - mx) ** 2 for x, _ in pts) * weeks_left


def usual(values, least=1.0):
    """Normal range: average plus or minus one standard deviation. Needs a week of earlier values."""
    if len(values) < 7:
        return None
    m = sum(values) / len(values)
    return m, max(least, math.sqrt(sum((v - m) ** 2 for v in values) / len(values)))


# Garmin's own "Typical Range" isn't something GARMIN_KEY can fetch, so this is fitted to nine nights of it, 20 to 31 December 2026: within 1 ms on all of them.
# The weekly "baseline" Garmin does send is another, wider range. A log scale, because HRV spreads more upwards than downwards.
HRV_DAYS, HRV_WIDTH = 84, 1.27


def hrv_ranges(days):
    """The normal HRV range for each measured night, from the 12 weeks before it, so it moves a little from night to night."""
    seen, out = [], {}
    for d in sorted(days, key=lambda d: d["id"]):
        if d.get("hrv"):
            first = str(date.fromisoformat(d["id"]) - timedelta(HRV_DAYS))
            r = usual([v for night, v in seen if night >= first], .015)
            if r:
                out[d["id"]] = [round(math.exp(r[0] + side * HRV_WIDTH * r[1])) for side in (-1, 1)]
            seen.append((d["id"], math.log(d["hrv"])))
    return out


COST, DRAIN_HALF = 4, 12  # readiness: this much load costs one point, and half of the cost is gone after this many hours


def readiness(days, today, sessions=(), clock=0):
    """Magni's own estimate, 0 to 100. The night sets it (your normal HRV and resting heart rate give 75), and training since then drains it."""
    now, before = days.get(str(today), {}), [d for k, d in days.items() if str(today - timedelta(28)) <= k < str(today)]
    clamp = lambda v: max(0, min(100, v))
    parts, ranges = [], {}
    if now.get("sleep"):
        parts.append((.35, clamp(now["sleep"] / 8 * 100)))
    for key, weight, sign in (("hrv", .4, 1), ("rhr", .25, -1)):
        r = usual([d[key] for d in before if d.get(key)])
        if r:
            ranges[key] = [round(r[0] - r[1]), round(r[0] + r[1])]
            if now.get(key):
                parts.append((weight, clamp(75 + sign * 15 * (now[key] - r[0]) / r[1])))
    score = round(sum(w * v for w, v in parts) / sum(w for w, _ in parts)) if len(parts) > 1 else None
    costs = [(s["load"] / COST * .5 ** (max(0, clock - s["end"]) / 3600 / DRAIN_HALF), s) for s in sessions]
    costs = [(c, s) for c, s in costs if c >= 2]  # so the reasons shown add up to the drop
    morning, score = score, score and max(0, round(score - min(60, sum(c for c, _ in costs))))
    level = None if score is None else "good" if score >= 70 else "ok" if score >= 50 else "low"
    return {"score": score, "level": level, "morning": morning, "drained_by": [{"sport": s["sport"], "date": s["date"], "points": round(c)} for c, s in costs], "ranges": ranges, **{k: now.get(k) for k in ("sleep", "hrv", "rhr", "battery")}}


def race_time(run, km):
    """Riegel's formula: what this run suggests for another distance."""
    got = [(run["km"], run["secs"])] + [(float(d), t) for d, t in run["best"].items() if t]
    return min((t * (km / d) ** 1.06 for d, t in got if d >= 3 and t > 0), default=None)


def load(s):
    """How much a session took out of you: minutes times heart-rate zone, and half for time below zone 1. Without heart rate it counts as easy, zone 2."""
    zones = s.get("zones") or []
    return round((sum((i + 1) * z for i, z in enumerate(zones)) + max(0, s["secs"] - sum(zones)) / 2) / 60 if s.get("hr") else s["secs"] / 60 * 2)


# ponytail: rough standard numbers, the same for everyone and every muscle. If the figure often disagrees with how you feel, change these.
HALF = 30  # hours until half of a muscle's fatigue is gone
LEVELS = (1.5, 3.5, 7)  # from here on: slightly tired, tired, very tired. 1 is about one hard set
SORE = 5  # a muscle you say is sore counts as at least this: tired for about 15 hours, fresh after about two days
TIRED = ("fresh", "slightly tired", "tired", "very tired")
# Hard sets per 20 points of load. Judged so that an easy 2.5-hour ski trip is gone in about two days: after a 50 km race, skiers' leg strength
# was back within 24 hours and the soreness within 48. Running and slalom brake with the legs, so they cost more.
CARDIO = {"Run": {"calves": .6, "quadriceps": .5, "hamstrings": .4, "glutes": .35, "lower_back": .15},
          "Hike": {"quadriceps": .4, "glutes": .35, "calves": .35, "hamstrings": .2, "lower_back": .15},
          "Walk": {"calves": .25, "quadriceps": .2, "glutes": .2, "hamstrings": .1},
          "Bike": {"quadriceps": .35, "glutes": .25, "hamstrings": .15, "calves": .15, "lower_back": .1},
          # Mountain touring (fjellski): mostly legs. Skating and double poling would need more arms.
          "Ski": {"quadriceps": .35, "glutes": .35, "hamstrings": .25, "calves": .25, "lower_back": .2, "triceps": .2, "lats": .15, "shoulders": .15, "abdominals": .15},
          "Slalom": {"quadriceps": .6, "glutes": .4, "hamstrings": .4, "lower_back": .25, "abdominals": .2, "calves": .2},
          "Swim": {"lats": .4, "shoulders": .4, "triceps": .25, "upper_back": .25, "chest": .15, "abdominals": .15}}

CLIMB = {"quadriceps": .5, "glutes": .5, "calves": .3, "hamstrings": .2}  # sets per 100 m up on foot. Stands in for the way down too, which Garmin's list doesn't give


def fatigue(sessions, split, now, sore=None):
    """An estimate of how tired each muscle is right now. Hard sets and time on your legs add to it, and it fades steadily.
    `sore` is when you last said a muscle was sore. It lifts a figure that's too low, and never lowers one."""
    out, blind = {}, None
    for s in sessions:
        hits, sets = Counter(), Counter()
        for e in s.get("exercises", []):
            work = [x for x in e["sets"] if x[0] != "warmup"]
            for m, share in split(e).items():
                hits[m] += share * sum(1.25 if x[0] == "failure" else 1 for x in work)
                sets[m] += share * len(work)
        if not s.get("exercises"):
            hits.update({m: share * min(s["load"], 400) / 20 for m, share in CARDIO.get(s["sport"], {}).items()})
            if s["sport"] in ("Run", "Hike", "Walk"):
                hits.update({m: share * min(s.get("up") or 0, 2000) / 100 for m, share in CLIMB.items()})  # a Counter adds
            if s["type"] == "lift" and now - s["end"] < 3 * 86400:
                blind = s["date"]  # a gym visit nobody logged: Garmin doesn't know which muscles
        fade = .5 ** (max(0, now - s["end"]) / 3600 / HALF)
        for m, v in hits.items():
            if v:
                o = out.setdefault(m, {"points": 0, "from": []})
                o["points"], o["last"] = o["points"] + v * fade, s["date"]
                if v * fade >= .5:
                    o["from"] = [{"id": s["id"], "date": s["date"], "name": s["name"], "secs": s["secs"], "up": s.get("up"), "sets": sets[m], "points": round(v * fade, 2)}, *o["from"]]
    for m, at in (sore or {}).items():
        least = SORE * .5 ** (max(0, now - at) / 3600 / HALF)
        if least >= LEVELS[0]:
            o = out.setdefault(m, {"points": 0, "from": []})
            o["points"], o["sore"] = max(o["points"], least), at
    for o in out.values():
        o["from"] = sorted(o["from"], key=lambda f: -f["points"])[:4]  # what tired it most comes first
    out.pop("other", None)
    return {"at": now, "half": HALF, "levels": LEVELS, "blind": blind, "muscles": {m: {**o, "points": round(o["points"], 2)} for m, o in out.items()}}


def tired_now(f):
    """The same in words, for Mimir. Fresh muscles are left out."""
    return {m: {"level": TIRED[sum(o["points"] >= v for v in LEVELS)], "hours_until_fresh": round(HALF * math.log2(o["points"] / LEVELS[0])), **({"they_say_its_sore": True} if o.get("sore") else {})}
            for m, o in f["muscles"].items() if o["points"] >= LEVELS[0]}


def shape_curve(sessions, today, days=42):
    """Fitness is the average load over about 42 days, fatigue over about 7. The gap between them says how fresh you are."""
    daily = Counter()
    for s in sessions:
        daily[s["date"]] += s["load"]
    fit = tired = 0
    out = []
    for d in (today - timedelta(i) for i in range(240, -1, -1)):
        fit, tired = fit + (daily[str(d)] - fit) / 42, tired + (daily[str(d)] - tired) / 7
        out.append({"date": str(d), "load": daily[str(d)], "fitness": round(fit, 1), "fatigue": round(tired, 1)})
    return out[-days:]


def race_guess(sessions):
    """What your best run in the latest 12 weeks of running suggests for each distance."""
    runs = [s for s in sessions if s["type"] == "run" and s["km"] >= 3]
    if not runs:
        return None
    runs = [s for s in runs if date.fromisoformat(s["date"]) > date.fromisoformat(runs[-1]["date"]) - timedelta(84)]
    return {"until": runs[-1]["date"], "times": [[name, min(race_time(s, km) for s in runs)] for km, name in RACES.items()]}


def records(sessions):
    """Your real best times, as Garmin measured them inside any run. The fastest stretch counts, also in a longer run."""
    out = []
    for km, name in {1: "1K", **RACES}.items():
        done = [(s["best"][str(km)], s["date"], s["id"]) for s in sessions if s["type"] == "run" and (s.get("best") or {}).get(str(km))]
        out.append([name, *(min(done) if done else (None, None, None))])
    return out


def year_review(sessions):
    years = defaultdict(list)
    for s in sessions:
        years[s["date"][:4]].append(s)
    out = {}
    for year, group in years.items():
        days, months, sports, weeks = Counter(), [0] * 12, defaultdict(lambda: [0, 0, 0]), Counter()
        for s in group:
            d, h = date.fromisoformat(s["date"]), s["secs"] / 3600
            days[s["date"]] += round(s["secs"] / 60)
            months[d.month - 1] += h
            weeks[str(d - timedelta(d.weekday()))] += h
            for i, v in enumerate((h, 1, s.get("km") or 0)):
                sports[s["sport"]][i] += v
        streak = best = (0, None)
        for d in sorted(days):
            streak = (streak[0] + 1 if str(date.fromisoformat(d) - timedelta(1)) in days else 1, d)
            best = max(best, streak, key=lambda x: x[0])
        far = max((s for s in group if s.get("km")), key=lambda s: s["km"], default=None)
        out[year] = {"count": len(group), "days": days, "months": months, "sports": sorted(([k, *v] for k, v in sports.items()), key=lambda x: -x[1]), "hours": sum(months),
                     "km": sum(s.get("km") or 0 for s in group if s["type"] == "run"), "up": sum(s.get("up") or 0 for s in group), "lifted": sum(s["vol"] for s in group),
                     "streak": best, "week": max(weeks.items(), key=lambda x: x[1]), "far": far and [far["sport"], far["km"], far["date"]]}
    return out


def older(store, day, keys):
    """The 12 weeks up to an earlier day, for when there's nothing recent to show."""
    then = build(store, date.fromisoformat(day), False)
    return {"until": day, **{k: then[k] for k in ("weeks", *keys)}}


def build(store, today, look_back=True):
    """Everything the page shows, worked out from saved data."""
    monday = today - timedelta(today.weekday())
    weeks = [monday - timedelta(7 * i) for i in range(11, -1, -1)]
    index = lambda s: (date.fromisoformat(s["date"]) - weeks[0]).days // 7
    templates, moves = store.get("templates", {}), exercises(store)
    places = store.get("places", {})
    everything = [s for s in merge([named(g, places) for g in store.since("garmin", "0")], store.since("hevy", "0"), store.since("magni", "0")) if s["date"] <= str(today)]
    sessions = [s for s in everything if s["date"] >= str(weeks[0])]

    kind = lambda e: moves.get(e["title"]) or templates.get(e["tid"], {})
    split = lambda e: shares(e["title"], kind(e).get("muscle") or "other", kind(e).get("helps"))
    best, last, counts, muscles = defaultdict(lambda: [None] * 12), {}, Counter(), Counter()
    volume, hours = [0] * 12, [[0, 0, 0] for _ in weeks]
    marks, latest = defaultdict(dict), {}
    for s in everything:
        w = index(s)
        s["vol"], s["sets"], s["prs"], s["load"] = 0, [], [], load(s)
        s.setdefault("sport", {"run": "Run", "lift": "Strength"}.get(s["type"], "Other"))  # saved before Magni kept the sport
        if w >= 0:
            hours[w][("run", "lift", "other").index(s["type"])] += s["secs"] / 3600
        for e in s.get("exercises", []):
            t = kind(e)
            work = [x for x in e["sets"] if x[0] != "warmup"]
            # Only plain weight-and-reps exercises: on an assisted pull-up, more kilos means less work.
            loaded = [x for x in work if x[1] and x[2] and t.get("type", "weight_reps") == "weight_reps"]
            s["vol"] += sum(x[1] * x[2] for x in loaded)
            if date.fromisoformat(s["date"]) > today - timedelta(28):
                for m, share in split(e).items():
                    muscles[m] += share * len(work)
            if work:
                top = max(work, key=lambda x: (epley(x[1] or 0, x[2] or 0), x[2] or 0, x[3] or 0))
                s["sets"].append([e["title"], len(work), set_text(top)])
                if w >= 0:
                    last[e["title"]] = set_text(top)
            est = max((epley(x[1], x[2]) for x in loaded if x[2] <= 12), default=None)  # high reps make the estimate useless
            if e["sets"]:
                latest[e["title"]] = [s["date"], e["sets"]]
            if loaded:
                new = {"Heaviest": max(x[1] for x in loaded), "Estimated max": est and round(est, 1)}
            elif any(x[1] for x in work):  # assisted or weighted bodyweight: more kilos can mean either
                new = {}
            else:
                new = {"Most reps": max((x[2] or 0 for x in work), default=0), "Longest": max((x[3] or 0 for x in work if not x[2]), default=0)}
            old, new = marks[e["title"]], {k: v for k, v in new.items() if v}
            beaten = [[e["title"], k, v] for k, v in new.items() if k in old and v > old[k]]
            s["prs"] = [p for p in s["prs"] if not beaten or p[0] != e["title"]] + beaten[:1]
            old.update({k: max(v, old.get(k, 0)) for k, v in new.items()})
            if est and w >= 0:
                counts[e["title"]] += 1
                best[e["title"]][w] = max(best[e["title"]][w] or 0, round(est, 1))
        if w >= 0:
            volume[w] += s["vol"]

    recent = sum(monday - timedelta(28) <= date.fromisoformat(s["date"]) < monday for s in sessions) / 4
    goals = []
    for g in store.get("goals", []):
        g = dict(g)
        if g["kind"] == "weekly":
            goals.append({**g, "name": f"Train {g['to']} times a week", "now": recent, "ok": recent >= g["to"] if sessions else None,
                          "done": sum(index(s) == 11 for s in sessions)})
            continue
        if g["kind"] == "lift":
            series, up = best[g["exercise"]] if g["exercise"] in best else [None] * 12, True
            g["name"], g["what"] = f"{g['exercise']} {g['to']:g} kg", "Estimated one-rep max"
        else:
            series, up = [None] * 12, False
            for s in sessions:
                t = race_time(s, g["km"]) if s["type"] == "run" else None
                if t:
                    series[index(s)] = min(series[index(s)] or t, t)
            g["name"], g["what"] = f"{RACES[g['km']]} in {mmss(g['to'])}", f"Estimated {RACES[g['km']]} time"
        pick = max if up else min
        near, known = [v for v in series[-4:] if v], [v for v in series if v]
        now = pick(near) if near else known[-1] if known else None
        start = g.get("from") or (known[0] if known else None)
        left = max(0, (date.fromisoformat(g["by"]) - today).days / 7)
        change = forecast(series, left)
        at = None if change is None or now is None else max(now * .5, now + change)
        reached = now is not None and (now >= g["to"] if up else now <= g["to"])
        ok = True if reached else None if at is None else at >= g["to"] if up else at <= g["to"]
        pct = 1 if reached else 0 if now is None or start == g["to"] else max(0, min(1, (now - start) / (g["to"] - start)))
        goals.append({**g, "from": start, "now": now, "at": at, "ok": ok, "reached": reached, "pct": pct, "weeks": round(left)})

    plan = next((p for p in store.since("planned", today) if p["date"] == str(today) and p.get("session")), None)
    now = time.time() if today == date.today() else datetime.combine(today + timedelta(1), datetime.min.time()).timestamp()
    tired = fatigue(everything, split, now, store.get("sore")) if look_back else None
    # Goals, forecasts and recovery stay about today: old training says little about them.
    days = {d["id"]: d for d in store.since("day", today - timedelta(28))}
    normal = hrv_ranges(store.since("day", "0"))
    night = look_back and not any(d > str(today - timedelta(14)) for d in days) and store.newest("day")
    keys = ("sleep", "deep", "rem", "light", "awake", "score", "hrv", "rhr", "stress", "steps", "step_goal")
    lifted, trained = look_back and not best and store.newest("hevy", "magni"), look_back and not sessions and store.newest("garmin", "hevy", "magni")
    old = {"strength": older(store, lifted, ("lifts", "maxes", "last", "volume", "muscles")) if lifted else None,
           "workouts": older(store, trained, ("sessions", "hours")) if trained else None,
           "recovery": older(store, night, ("readiness", "nights")) if night else None}
    maxes = {k: max(v for v in b if v) for k, b in best.items() if any(b)}
    if lifted:
        maxes, last = old["strength"]["maxes"], {**old["strength"]["last"], **last}
    return {"older": old, "today": str(today), "weeks": [str(w) for w in weeks], "readiness": readiness(days, today, everything if look_back else (), now),
            "nights": [{"date": str(d), **{k: days.get(str(d), {}).get(k) for k in keys}, "hrv_range": normal.get(str(d))} for d in (today - timedelta(i) for i in range(27, -1, -1))],
            "lifts": {k: best[k] for k, _ in counts.most_common(4)}, "maxes": maxes, "last": last,
            "volume": volume, "hours": hours, "muscles": [(m, n) for m, n in muscles.most_common() if n], "goals": goals,
            "sessions": [{k: s.get(k) for k in ("id", "date", "at", "type", "sport", "name", "secs", "km", "hr", "vol", "sets", "source")} | {"week": index(s)}
                         for s in reversed(sessions)],
            "plan": plan, "fatigue": tired, **(extras(store, today, everything) if look_back else {}),
            # ponytail: the newest 100 lifting workouts in full. Fetch older ones when asked if that ever feels short.
            "log": [{k: s.get(k) for k in ("id", "date", "name", "note", "source", "start", "end", "exercises")} for s in reversed(everything) if s.get("exercises")][:100],
            "exercises": {n: {"type": t.get("type"), "clip": CLIPS.get(n), "muscle": t.get("muscle") or "other", "helps": [m for m, v in shares(n, t.get("muscle") or "other", t.get("helps")).items() if v < 1], "best": marks.get(n, {}), "date": latest.get(n, [None])[0], "last": latest.get(n, [None, []])[1],
                              "timed": "duration" in (t.get("type") or "") or n in latest and any(x[3] and not x[2] for x in latest[n][1])} for n, t in moves.items()}}


def extras(store, today, everything):
    """What the wider pages need, on top of the last 12 weeks."""
    weights = store.get("weights", {})
    return {"all": [{k: s.get(k) for k in ("id", "gid", "date", "at", "type", "sport", "name", "secs", "km", "hr", "max", "zones", "load", "vol", "sets", "prs", "source", "kcal", "up",
                                           "cadence", "stride", "ground", "bounce", "effect")} for s in reversed(everything)],
            "shape": shape_curve(everything, today), "races": race_guess(everything), "records": records(everything), "years": year_review(everything),
            "vo2": sorted(store.get("vo2", {}).items()), "fitness_age": store.get("fitness_age"),
            "weights": sorted(weights.items())[-60:], "zones": store.get("zones"),
            "planned": store.since("planned", today - timedelta(70)), "notes": store.get("notes", []), "saved": store.get("saved", [])}


SPORT_NAMES = ("Run", "Strength", "Bike", "Swim", "Hike", "Walk", "Ski", "Slalom", "Mobility", "Other")


def check_steps(r):
    """A run in whole minutes: walk to warm up, then run and walk a number of times, then walk to cool down."""
    r = {k: int(r[k]) for k in ("warm", "run", "walk", "times", "cool")}
    assert all(0 <= r[k] <= 60 for k in ("warm", "walk", "cool")) and 1 <= r["run"] <= 600 and 1 <= r["times"] <= 30
    return r


def check_planned(p, today):
    try:
        d = date.fromisoformat(p["date"])
        assert today - timedelta(60) <= d <= today + timedelta(370) and p["sport"] in SPORT_NAMES
        steps = check_steps(p["steps"]) if p["sport"] == "Run" and p.get("steps") else None
        title, minutes = p["title"].strip(), steps["warm"] + steps["times"] * (steps["run"] + steps["walk"]) + steps["cool"] if steps else int(p["minutes"])
        assert 0 < len(title) <= 80 and 5 <= minutes <= 900
        return {"id": secrets.token_hex(6), "date": str(d), "sport": p["sport"], "title": title, "minutes": minutes, **({"steps": steps} if steps else {})}
    except (AssertionError, AttributeError, KeyError, TypeError, ValueError, OverflowError):
        raise Problem("Check the plan: it needs a day, a title and 5 to 900 minutes.") from None


def new_goal(d, today):
    """Check a goal from the page before saving it."""
    try:
        kind, to = d["kind"], float(d["to"])
        goal = {"id": secrets.token_hex(4), "kind": kind, "to": to, "set": str(today)}
        if kind == "weekly":
            assert 1 <= to <= 14 and to == int(to)
            return {**goal, "to": int(to)}
        assert today < date.fromisoformat(d["by"]) < today + timedelta(3660)
        goal["by"] = d["by"]
        if kind == "lift":
            assert 1 <= to <= 600 and isinstance(d["exercise"], str) and 0 < len(d["exercise"]) <= 100
            return {**goal, "exercise": d["exercise"]}
        assert kind == "run" and float(d["km"]) in RACES and 600 <= to <= 36000
        return {**goal, "km": float(d["km"])}
    except (AssertionError, KeyError, TypeError, ValueError):
        raise Problem("Check the goal: it needs a sensible target and a date in the future.") from None
