"""Exercises, the muscles they train, and checking a logged workout."""
import re
from datetime import datetime

from store import Problem

# ---------- exercises and their muscles ----------
# ponytail: guess an exercise's muscle from its English name. First match wins; anything else is "other".
MUSCLES = [("hamstrings", "leg curl|romanian|rdl|good morning|nordic|stiff leg|deadlift"), ("quadriceps", "squat|leg press|leg extension|lunge|step up|step-up"),
           ("lats", "pulldown|pull up|chin up|pullover"), ("calves", "calf"), ("abdominals", "plank|crunch|sit up|leg raise|knee raise|ab wheel|russian twist"),
           ("triceps", "tricep|skullcrusher|pushdown|close grip|dip"), ("glutes", "hip thrust|glute|hip abduction|kickback"), ("shoulders", "shoulder|overhead press|lateral raise|front raise|rear delt|reverse fly|arnold|face pull|military"),
           ("upper_back", "row"), ("traps", "shrug"), ("lower_back", "back extension|hyperextension"),
           ("forearms", "wrist|forearm"), ("biceps", "curl"), ("chest", "bench|chest|incline press|push up|fly|pec")]


# Muscles that help out, judged by name until you choose them yourself. First match wins; they get half a set.
HELPERS = [("reverse fly|rear delt|face pull", ("upper_back",)), ("bench press|chest press|incline press|push up|dip", ("chest", "triceps", "shoulders")),
           ("overhead press|shoulder press|military|arnold", ("shoulders", "triceps")), ("deadlift|rdl|good morning", ("hamstrings", "glutes", "lower_back", "traps", "forearms")),
           ("pulldown|pull up|chin up", ("lats", "biceps", "upper_back")), ("squat|leg press|lunge|step up|step-up", ("quadriceps", "glutes", "hamstrings")),
           ("hip thrust", ("glutes", "hamstrings")), ("leg curl", ()), ("curl", ("biceps", "forearms")), ("row", ("upper_back", "lats", "biceps"))]


def shares(name, main, helps=None):
    """Which muscles a set of this exercise counts for: 1 for the main one, a half for each helper."""
    low = name.lower()
    if helps is None:
        helps = next((m for words, m in HELPERS if any(w in low for w in words.split("|"))), ())
    return {**dict.fromkeys(helps, .5), main: 1}


def chosen(d):
    """The muscles picked for an exercise. Without "helps", the helpers are judged by its name."""
    names = {m for m, _ in MUSCLES}
    assert d["muscle"] in {"other", *names}
    if d.get("helps") is None:
        return {"muscle": d["muscle"]}
    assert isinstance(d["helps"], list) and len(d["helps"]) <= len(names) and set(d["helps"]) <= names
    return {"muscle": d["muscle"], "helps": [m for m in dict.fromkeys(d["helps"]) if m != d["muscle"]]}


# Ready to pick from the first day, under Hevy's names so they match the imported history.
# Main muscle, type, helping muscles, names. Leave names in once they've been logged: their sets are counted by this list.
LIBRARY = {name: {"title": name, "type": kind, "muscle": main, "helps": helps.split()} for main, kind, helps, names in (
    ("chest", "weight_reps", "triceps shoulders", "Bench Press (Barbell)|Bench Press (Dumbbell)|Incline Bench Press (Barbell)|Incline Bench Press (Dumbbell)|Chest Press (Machine)|Incline Chest Press (Machine)"),
    ("chest", "weight_reps", "", "Butterfly (Pec Deck)|Chest Fly (Machine)|Chest Fly (Dumbbell)|Cable Fly Crossovers"),
    ("chest", "bodyweight_reps", "triceps shoulders", "Push Up|Chest Dip"),
    ("chest", "bodyweight_assisted_reps", "triceps shoulders", "Chest Dip (Assisted)"),
    ("lats", "weight_reps", "biceps upper_back", "Lat Pulldown (Cable)|Lat Pulldown (Machine)|Lat Pulldown - Close Grip (Cable)"),
    ("lats", "weight_reps", "", "Straight Arm Lat Pulldown (Cable)"),
    ("lats", "bodyweight_reps", "biceps upper_back", "Pull Up|Chin Up"),
    ("lats", "bodyweight_assisted_reps", "biceps upper_back", "Pull Up (Assisted)|Chin Up (Assisted)"),
    ("upper_back", "weight_reps", "lats biceps lower_back", "Bent Over Row (Barbell)|T Bar Row"),
    ("upper_back", "weight_reps", "lats biceps", "Bent Over Row (Dumbbell)|Dumbbell Row|Seated Cable Row - V Grip (Cable)|Seated Row (Machine)|Chest Supported Incline Row (Dumbbell)"),
    ("shoulders", "weight_reps", "triceps", "Overhead Press (Barbell)|Overhead Press (Dumbbell)|Shoulder Press (Dumbbell)|Seated Shoulder Press (Machine)|Arnold Press (Dumbbell)"),
    ("shoulders", "weight_reps", "", "Lateral Raise (Dumbbell)|Lateral Raise (Cable)|Lateral Raise (Machine)|Front Raise (Dumbbell)"),
    ("shoulders", "weight_reps", "upper_back", "Face Pull|Rear Delt Reverse Fly (Dumbbell)|Rear Delt Reverse Fly (Machine)"),
    ("traps", "weight_reps", "forearms", "Shrug (Barbell)|Shrug (Dumbbell)"),
    ("biceps", "weight_reps", "forearms", "Bicep Curl (Barbell)|Bicep Curl (Dumbbell)|Bicep Curl (Cable)|EZ Bar Biceps Curl|Hammer Curl (Dumbbell)|Preacher Curl (Barbell)|Preacher Curl (Machine)|Seated Incline Curl (Dumbbell)"),
    ("triceps", "weight_reps", "", "Triceps Pushdown|Triceps Rope Pushdown|Overhead Triceps Extension (Cable)|Triceps Extension (Dumbbell)|Skullcrusher (Barbell)"),
    ("triceps", "weight_reps", "chest shoulders", "Bench Press - Close Grip (Barbell)"),
    ("triceps", "bodyweight_reps", "chest shoulders", "Bench Dip|Triceps Dip"),
    ("forearms", "duration", "", "Dead Hang"),
    ("forearms", "duration", "traps abdominals", "Farmers Walk"),
    ("abdominals", "weight_reps", "", "Cable Crunch"),
    ("abdominals", "bodyweight_reps", "", "Hanging Leg Raise|Hanging Knee Raise|Crunch|Sit Up|Ab Wheel|Dead Bug|Russian Twist (Bodyweight)"),
    ("abdominals", "duration", "", "Plank|Side Plank"),
    ("lower_back", "weight_reps", "glutes hamstrings", "Back Extension (Machine)|Back Extension (Weighted Hyperextension)"),
    ("lower_back", "bodyweight_reps", "glutes hamstrings", "Back Extension (Hyperextension)"),
    ("glutes", "weight_reps", "hamstrings", "Hip Thrust (Barbell)|Hip Thrust (Machine)"),
    ("glutes", "weight_reps", "hamstrings lower_back", "Kettlebell Swing"),
    ("glutes", "weight_reps", "", "Hip Abduction (Machine)|Glute Kickback (Machine)"),
    ("glutes", "bodyweight_reps", "hamstrings", "Glute Bridge|Single Leg Glute Bridge"),
    ("quadriceps", "weight_reps", "glutes hamstrings lower_back", "Squat (Barbell)|Front Squat"),
    ("quadriceps", "weight_reps", "glutes hamstrings", "Goblet Squat|Hack Squat (Machine)|Leg Press (Machine)|Bulgarian Split Squat|Lunge (Barbell)|Lunge (Dumbbell)|Walking Lunge (Dumbbell)|Dumbbell Step Up"),
    ("quadriceps", "weight_reps", "", "Leg Extension (Machine)"),
    ("quadriceps", "duration", "glutes", "Wall Sit"),
    ("hamstrings", "weight_reps", "glutes quadriceps lower_back traps forearms", "Deadlift (Barbell)|Deadlift (Trap Bar)"),
    ("hamstrings", "weight_reps", "glutes lower_back traps forearms", "Romanian Deadlift (Barbell)|Romanian Deadlift (Dumbbell)"),
    ("hamstrings", "weight_reps", "glutes", "Single Leg Romanian Deadlift (Dumbbell)"),
    ("hamstrings", "weight_reps", "", "Seated Leg Curl (Machine)|Lying Leg Curl (Machine)"),
    ("calves", "weight_reps", "", "Standing Calf Raise (Machine)|Standing Calf Raise (Dumbbell)|Seated Calf Raise|Calf Press (Machine)"),
    ("calves", "bodyweight_reps", "", "Single Leg Standing Calf Raise")) for name in names.split("|")}


def guess(name):
    if name in LIBRARY:
        return dict(LIBRARY[name])
    low = name.lower()
    # On assisted or weighted bodyweight moves the kilos aren't the whole load, so they can't give an estimated max.
    return {"title": name, "type": "other" if "assisted" in low or "(weighted)" in low else "weight_reps",
            "muscle": next((m for m, words in MUSCLES if any(w in low for w in words.split("|"))), "other")}


# ---------- workouts logged in Magni ----------
SETS = ("normal", "warmup", "dropset", "failure")
KINDS = ("weight_reps", "bodyweight_reps", "bodyweight_assisted_reps", "duration")


def exercises(store):
    """Every exercise Magni knows, by title: the imported history has more than one id for some, titles don't change."""
    # the library beats the imported ones: some of their types are only guesses
    return {**{t["title"]: t for t in store.get("templates", {}).values()}, **LIBRARY, **store.get("exercises", {})}


def check_workout(d, known, now, blank=False):
    """Returns the workout as it's stored, and the exercises it adds. The phone keeps its copy until this has worked. `blank` allows sets not filled in yet."""
    def number(v, lo, hi, whole=False):
        assert v is None or type(v) in ((int,) if whole else (int, float)) and lo <= v <= hi
        return v

    def text(v, most, least=0):
        v = v.strip()
        assert least <= len(v) <= most
        return v
    try:
        assert re.fullmatch(r"[0-9a-f]{24}", d["id"]) and 1e9 < d["start"] <= d["end"] <= now + 86400 and d["end"] - d["start"] <= 86400
        assert isinstance(d["exercises"], list) and 1 <= len(d["exercises"]) <= 40
        done, new = [], {}
        for e in d["exercises"]:
            name = text(e["title"], 100, 1)
            if name not in known and name not in new:
                if "type" in e:
                    assert e["type"] in KINDS
                new[name] = {"title": name, "type": e["type"], **chosen(e)} if "type" in e else guess(name)
            assert isinstance(e["sets"], list) and 1 <= len(e["sets"]) <= 60
            sets = []
            for kind, kg, reps, secs in e["sets"]:
                assert kind in SETS and (reps or secs or blank)
                sets.append([kind, number(kg, 0, 1500), number(reps, 1, 5000, True), number(secs, 1, 86400)])
            done.append({"tid": name, "title": name, "note": text(e.get("note") or "", 500), "sets": sets})
        local = datetime.fromtimestamp(d["start"]).astimezone()
        return {"id": d["id"], "date": str(local.date()), "at": local.strftime("%H:%M"), "type": "lift", "sport": "Strength", "name": text(d["name"], 80, 1), "note": text(d.get("note") or "", 2000),
                "start": d["start"], "end": d["end"], "secs": d["end"] - d["start"], "exercises": done}, new
    except (AssertionError, AttributeError, KeyError, OSError, OverflowError, TypeError, ValueError):
        raise Problem("Magni couldn't save that workout. Check that it has a name, and that every set has sensible numbers.") from None
