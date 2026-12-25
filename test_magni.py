"""Run with: python3 test_magni.py   (uses fake Garmin, Hevy and Claude servers; never touches your accounts)"""
import json, os, tempfile, threading, urllib.error, urllib.request
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import demo, magni

TODAY = date(2026, 12, 23)


def serve(h):
    s = ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s, f"http://127.0.0.1:{s.server_port}"


class Fake(BaseHTTPRequestHandler):
    """Garmin, Hevy and Claude in one, over real HTTP."""
    data, log, tokens, fail, events, claude = demo.Demo(TODAY), [], 0, {}, [], None

    def log_message(self, *a): pass

    def send(self, status, body=""):
        body = body if isinstance(body, bytes) else (body if isinstance(body, str) else json.dumps(body)).encode()
        self.send_response(status); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        path, _, q = self.path.partition("?")
        p = dict(urllib.parse.parse_qsl(q)); Fake.log.append((path, p))
        if path in Fake.fail: return self.send(Fake.fail[path])
        if path.startswith("/v1/"):
            if self.headers["api-key"] != "hevy-key": return self.send(401)
            field = path.split("/")[-1]
            rows = Fake.events if field == "events" else Fake.data.pages(path, field, 0)
            size, page = int(p["pageSize"]), int(p["page"])
            assert size <= (100 if field == "exercise_templates" else 10)
            return self.send(200, {"page": page, "page_count": -(-len(rows) // size), field: rows[(page - 1) * size:page * size]})
        if self.headers["Authorization"] != f"Bearer token{Fake.tokens}": return self.send(401)
        if "startDate" in p and "dailySleep" in path: assert (date.fromisoformat(p["endDate"]) - date.fromisoformat(p["startDate"])).days <= 30
        p.update({k: int(p[k]) for k in ("start", "limit") if k in p})
        if "download-service" in path: return self.send(200, Fake.data.file(path))
        got = Fake.data.get(path, **p)
        self.send(200, got) if got != {"hrvSummaries": []} else self.send(204)

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"] or 0)); Fake.log.append((self.path, json.loads(body or "null")))
        if self.path in Fake.fail: return self.send(Fake.fail[self.path])
        if self.path.endswith("/token"):
            if self.headers["Authorization"] != "ApiKey garmin-key": return self.send(401)
            Fake.tokens += 1; return self.send(200, f"token{Fake.tokens}")
        if self.path.startswith("/v1/messages"): return self.send(200, Fake.claude)
        self.send(201, {})


def refused(f, *a):
    try: f(*a)
    except magni.Problem as e: return str(e)
    raise AssertionError("should have been refused")


def calls(path): return [b for p, b in Fake.log if p.startswith(path)]


def main():
    # maths
    assert magni.epley(100, 1) == 100 and round(magni.epley(80, 6)) == 96
    assert round(magni.forecast([None, 10, 11, 12, 13], 4), 6) == 4 and magni.forecast([1, 2, 3], 4) is None
    assert magni.mmss(2999.7) == "50:00" and magni.mmss(5400) == "1:30:00"
    g = lambda start, end, kind="lift": {"type": kind, "start": start, "end": end, "hr": 110}
    h = {"type": "lift", "start": 0, "end": 3600}
    assert [s["source"] for s in magni.merge([g(300, 3900)], [h])] == ["Hevy and Garmin"]
    assert len(magni.merge([g(3500, 7000)], [h])) == 2 and len(magni.merge([g(300, 3900, "run")], [h])) == 2
    assert magni.readiness({}, TODAY)["score"] is None

    # full sync over HTTP
    fake, url = serve(Fake)
    store = magni.Store(":memory:")
    garmin, hevy = magni.Garmin("garmin-key", url), magni.Hevy("hevy-key", url)
    now = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)
    magni.sync_garmin(store, garmin, TODAY); magni.sync_hevy(store, hevy, now)
    s = magni.build(store, TODAY)
    lifts = [x for x in s["sessions"] if x["type"] == "lift"]
    assert len(lifts) == len(list(Fake.data.workouts())) and all(x["source"] == "Hevy and Garmin" for x in lifts), "gym sessions count once"
    assert s["readiness"]["level"] == "good" and s["readiness"]["hrv"] == 58 and s["nights"][-1]["sleep"] == 7.4
    bench = s["lifts"]["Bench Press (Barbell)"]
    assert 83 < bench[0] < 86 and 90 < bench[10] < 92, bench
    n = len(s["sessions"])

    # second sync: short window, no duplicates, expired token renewed, Hevy edits and deletes applied
    garmin.token = "expired"; Fake.log.clear()
    first, second = list(Fake.data.workouts())[-2:]
    Fake.events = [{"type": "deleted", "id": first["id"]}, {"type": "updated", "workout": {**second, "title": "Renamed"}}, {"type": "updated", "workout": first}]
    magni.sync_garmin(store, garmin, TODAY); magni.sync_hevy(store, hevy, now)
    s2 = magni.build(store, TODAY)
    assert len(calls("/activitylist")) == 2 and len(calls("/sleep-service")) == 1, "one retry with a new token, then a short window"
    assert calls("/activitylist")[0]["startDate"] == "2026-12-16"
    assert any(x["name"] == "Renamed" for x in s2["sessions"])
    gone = [x for x in s2["sessions"] if x["date"] == first["start_time"][:10]]
    assert len(s2["sessions"]) == n and gone[0]["source"] == "Garmin", "deleted in Hevy, still known from the watch"

    # a brief Garmin outage is retried, a wrong key is not
    real, codes = magni.http, [504, 503]
    def flaky(*args):
        if codes: raise magni.HttpFail(codes.pop(0))
        return real(*args)
    magni.http, garmin.pause = flaky, 0
    try:
        garmin.get("/usersummary-service/v2/dailysummaries", startDate=TODAY, endDate=TODAY); assert not codes
        codes[:] = [401, 504]; fresh = magni.Garmin("k"); fresh.pause = 0
        try: fresh.get("/x"); assert False
        except magni.HttpFail as e: assert e.status == 401 and codes == [504]
    finally: magni.http = real

    # a failed sync keeps history and says why
    a = magni.App(store, today=lambda: TODAY); a.apis = lambda: (garmin, magni.Hevy("wrong", url))
    Fake.fail = {"/usersummary-service/v2/dailysummaries": 429}; a.sync()
    assert "too many" in a.errors["Garmin"] and "didn't accept" in a.errors["Hevy"] and len(magni.build(store, TODAY)["sessions"]) == n
    Fake.fail = {}; a.apis = lambda: (garmin, hevy); a.sync(); assert not a.errors
    assert a.state()["latest"]["garmin"] and magni.Store(":memory:").newest("garmin", "day") is None

    # the wider pages
    w = magni.build(store, TODAY); long = next(x for x in w["all"] if x["name"] == "Long run")
    t = a.track(str(long["gid"])); Fake.log.clear(); assert a.track(str(long["gid"])) == t and not Fake.log, "fetched once, then kept"
    assert abs(sum(k["km"] for k in t["splits"]) - long["km"]) < .1 and 200 < len(t["points"]) <= 241 and t["drift"] > 0
    assert abs(sum(k["pace"] * k["km"] for k in t["splits"]) - long["secs"]) < 15
    refused(a.track, "999")
    r = t["route"]; assert 200 < len(r) <= 1201 and all(59.9 < p[1] < 60.1 and 10.5 < p[2] < 10.9 for p in r) and r[-1][0] == t["points"][-1][0] and r == sorted(r)
    with store.tx(): store.put("track", {k: v for k, v in t.items() if k != "route"})
    assert a.track(str(long["gid"])) == t, "recordings saved before the map are fetched again"
    with store.tx(): store.put("track", {k: v for k, v in t.items() if k != "route"})
    a.apis = lambda: (None, None); assert "route" not in a.track(str(long["gid"])), "and still open when Garmin can't be reached"
    a.apis = lambda: (garmin, hevy); a.track(str(long["gid"]))

    # map squares are fetched once, and blank ones say so
    asked, kept, png = [], magni.DATA, b"\x89PNG" + b"x" * 2000
    with tempfile.TemporaryDirectory() as d:
        magni.DATA = Path(d); real = magni.http
        try:
            magni.http = lambda m, url, h: asked.append(url) or png
            assert magni.map_square("norway", 12, 5, 7) == magni.map_square("norway", 12, 5, 7) == png and len(asked) == 1 and asked[0].endswith("/12/7/5.png")
            refused(magni.map_square, "norway", 19, 0, 0); refused(magni.map_square, "world", 3, 8, 0)
            magni.http = lambda *x: png[:800]; refused(magni.map_square, "norway", 12, 6, 7)
        finally: magni.http, magni.DATA = real, kept
    try: magni.read_fit(b"\x0c" + b"x" * 40)
    except AssertionError: pass
    else: raise SystemExit("a file that isn't FIT must be refused")
    assert magni.load({"secs": 3600}) == 120 and magni.load({"secs": 3600, "hr": 120, "zones": [600, 1200, 0, 0, 60]}) == 70
    fake_day = lambda d, **k: {"date": d, "secs": 3600, "sport": "Run", "type": "run", "vol": 0, "km": 5, **k}
    y = magni.year_review([fake_day("2025-12-31"), fake_day("2026-01-01"), fake_day("2026-01-02", km=9), fake_day("2026-01-02"), fake_day("2026-03-05")])
    assert y["2026"]["streak"] == (2, "2026-01-02") and y["2026"]["count"] == 4 and y["2026"]["far"][1] == 9 and y["2026"]["months"][:3] == [3, 0, 1] and y["2025"]["hours"] == 1
    c = magni.shape_curve([{"date": str(TODAY - timedelta(i)), "load": 50} for i in range(200)], TODAY)
    assert c[-1]["fatigue"] == 50 and 48 < c[-1]["fitness"] < 50 and len(c) == 42
    assert dict(w["races"]["times"])["5K"] < dict(w["races"]["times"])["10K"] and w["zones"][-1] == 195 and w["weights"][-1] == ("2026-12-23", 79.4) and w["vo2"][-1] == ("2026-12-21", 48.6) and len(w["vo2"]) == 22

    one = lambda i, d, **b: {"id": i, "date": d, "type": "run", "best": b}
    r = magni.records([one(1, "2025-09-13", **{"5": 1744, "21.0975": 7630}), one(2, "2026-05-27", **{"5": 1540, "10": None}), {"id": 3, "date": "2026-01-01", "type": "lift"}])
    assert r == [["1K", None, None, None], ["5K", 1540, "2026-05-27", 2], ["10K", None, None, None], ["Half marathon", 7630, "2025-09-13", 1], ["Marathon", None, None, None]]
    assert magni.brief(w)["best_times_ever"][0]["distance"] == "1K"

    # a watch that was away for months: go back to its last day, not just a week
    late_store = magni.Store(":memory:"); late_store.set("garmin_day", "2026-12-23"); late_store.set("garmin_shape", magni.SHAPE)
    with late_store.tx(): late_store.put("day", {"id": "2026-10-13", "date": "2026-10-13", "rhr": 50})
    Fake.log.clear(); magni.sync_garmin(late_store, garmin, TODAY); assert calls("/activitylist")[0]["startDate"] == "2026-10-06"
    late_store.set("garmin_shape", 1); Fake.log.clear(); magni.sync_garmin(late_store, garmin, TODAY); assert calls("/activitylist")[0]["startDate"] == "2010-01-01" and calls("/usersummary-service")[0]["startDate"] == "2025-12-24"

    # goals
    a.goal({"kind": "lift", "exercise": "Bench Press (Barbell)", "to": 100, "by": "2027-06-01"}); a.goal({"kind": "run", "km": 10, "to": 2400, "by": "2027-02-28"})
    up, down = magni.build(store, TODAY)["goals"]
    assert up["ok"] is True and down["ok"] is False and 0 < up["pct"] < 1 and store.get("goals")[0]["from"] == bench[0]
    for bad in ({}, {"kind": "lift", "exercise": "x", "to": float("nan"), "by": "2027-06-01"}, {"kind": "weekly", "to": 99}, {"kind": "run", "km": 7, "to": 2400, "by": "2027-06-01"},
                {"kind": "run", "km": 10, "to": 2400, "by": "2020-01-01"}): refused(a.goal, bad)

    # Mimir
    plan = {"title": "Upper", "minutes": 45, "why": "Because.", "exercises": [{"exercise": "Bench Press (Barbell)", "sets": 3, "reps": 5, "seconds": None, "weight_kg": 80, "rest_seconds": 120, "note": "Easy"}]}
    def says(out, stop="end_turn"):
        if "reply" in out: out = {"week": None, **out}
        Fake.claude = {"id": "m", "type": "message", "role": "assistant", "model": magni.MODEL, "stop_reason": stop, "stop_sequence": None,
                       "usage": {"input_tokens": 1, "output_tokens": 1}, "content": [{"type": "text", "text": json.dumps(out)}]}
    try:
        import anthropic  # noqa: F401
    except ImportError:
        print("skipped the Mimir checks: run with .venv/bin/python to include them")
    else:
        magni.settings = lambda: {"ANTHROPIC_API_KEY": "claude-key"}
        os.environ["MAGNI_TEST_CLAUDE_URL"] = url
        says({"reply": "Done.", "session": plan}); a.ask("Plan today")
        sent = json.dumps(calls("/v1/messages")[-1])
        assert "Bench Press (Barbell)" in sent and not any(x in sent for x in ("hevy-key", "garmin-key", "claude-key", "DEMO0000", "demo-2026"))
        assert a.chat[-1]["planned"] and store.get("plan")["session"]["exercises"][0]["last"]
        says({"reply": "No.", "session": {**plan, "exercises": [{**plan["exercises"][0], "weight_kg": 5000}]}}); refused(a.ask, "x")
        says({"reply": "", "session": None}, "refusal"); assert "declined" in refused(a.ask, "x")
        says({"reply": "", "session": None}, "schema_enforcement_failed"); refused(a.ask, "x")
        assert len(a.chat) == 2, "failed answers leave no trace"

        # plans and notes
        a.planned({"date": "2026-12-26", "sport": "Hike", "title": "With friends", "minutes": 120})
        run = lambda d: {"date": d, "sport": "Run", "title": "Easy", "minutes": 40}
        kept = lambda: [(p["date"], p["title"]) for p in magni.build(store, TODAY)["planned"]]
        says({"reply": "Ok.", "session": None, "week": [run("2026-12-24"), run("2026-12-27")]}); a.ask("Plan my week")
        says({"reply": "Ok.", "session": None, "week": [run("2026-12-25")]}); a.ask("Change it")
        assert kept() == [("2026-12-25", "Easy"), ("2026-12-26", "With friends")], "a new plan replaces Mimir's own, never yours"
        assert [(p["title"], p.get("their_own")) for p in magni.brief(magni.build(store, TODAY))["planned_sessions"]] == [("Easy", None), ("With friends", True)], "Mimir is told which are yours"
        says({"reply": "Ok.", "session": None, "week": [run("2026-12-25"), run("2026-12-26"), {**run("2026-12-26"), "sport": "Hike", "title": "Shorter hike"}]}); a.ask("Shorten the hike")
        assert sorted(kept()) == [("2026-12-25", "Easy"), ("2026-12-26", "Easy"), ("2026-12-26", "Shorter hike")], "a new version takes the place of yours, never beside it"
        a.planned({"date": "2026-12-26", "sport": "Hike", "title": "With friends", "minutes": 120}); says({"reply": "Ok.", "session": None, "week": [run("2026-12-25")]}); a.ask("Back again")
        for wrong in ("2026-12-20", "2028-01-01", "soon"):
            says({"reply": "", "session": None, "week": [run(wrong)]}); refused(a.ask, "x")
        assert len(kept()) == 2
        a.note({"text": "Bad left knee"})
        told = magni.brief(magni.build(store, TODAY))
        assert told["asked_you_to_remember"] == ["Bad left knee"]
        assert "weight" not in str(told).replace("weight_kg", ""), "body weight stays here"

    # runs on the watch
    with tempfile.TemporaryDirectory() as d:
        w = magni.App(magni.Store(str(Path(d) / "w.db")), today=lambda: TODAY); w.apis = lambda: (garmin, None)
        steps = {"warm": 5, "run": 2, "walk": 1, "times": 5, "cool": 5}
        add = lambda day, **k: w.planned({"date": day, "sport": "Run", "title": "Easy", "minutes": 99, **k})
        shown = lambda: (lambda s: (s["runs"], s["changed"], len(s["unsure"])))(w.runs()[2])
        class NotFoundError(Exception): pass
        class Watch:
            log, broken, n = [], None, 0
            def did(self, name, *a):
                if name == self.broken: raise OSError
                self.log.append((name, *a)); self.n += 1; return self.n
            get_device_last_used = lambda self: {"userDeviceId": 165}
            upload_workout = lambda self, x: {"workoutId": self.did("upload", x["workoutName"], x["estimatedDurationInSecs"])}
            schedule_workout = lambda self, i, day: {"workoutScheduleId": self.did("schedule", i, day)}
            push_workout_to_device = lambda self, i, dev: self.did("push", i, dev)
            delete_workout = lambda self, i: self.did("delete", i)
            def unschedule_workout(self, i): raise NotFoundError
        fake = Watch(); real, magni.watch = magni.watch, lambda: fake
        add("2026-12-24", steps=steps); add("2026-12-20", steps=steps)
        assert magni.build(w.store, TODAY)["planned"][-1]["minutes"] == 25 and shown() == (1, True, 0), "length comes from the steps, and past runs aren't sent"
        w.send_runs(); assert fake.log == [("upload", "Easy", 1500), ("schedule", 1, "2026-12-24"), ("push", 1, 165)] and shown() == (1, False, 0)
        fake.log.clear(); w.send_runs(); assert not fake.log, "pressing again sends nothing"
        w.planned({"remove": w.store.since("planned", TODAY)[0]["id"]}); add("2026-12-26", minutes=30); assert shown() == (1, True, 0)
        w.send_runs(); assert [x[0] for x in fake.log] == ["delete", "upload", "schedule", "push"] and fake.log[0] == ("delete", 1) and fake.log[1][2] == 1800, "a changed plan replaces the old run"
        add("2026-12-27", steps=steps); fake.broken = "schedule"; refused(w.send_runs); half = w.store.get("watch")[-1]["workout"]
        fake.broken = None; fake.log.clear(); w.send_runs(); assert fake.log[0] == ("delete", half) and shown() == (2, False, 0), "a half-sent run is redone, not doubled"
        add("2026-12-28", steps=steps); fake.broken = "upload"; assert "2026-12-28" in refused(w.send_runs) and shown() == (3, True, 1)
        fake.broken = None; w.send_runs(); assert shown() == (3, False, 0)
        w.today = lambda: TODAY + timedelta(4); assert shown() == (2, False, 0), "a run that has passed needs no new press"
        magni.watch = real; magni.WATCH_LOGIN = Path(d) / "none"; assert "Log in" in refused(w.send_runs) and not w.state()["has"]["watch"]
        for bad in ({**steps, "times": 99}, {**steps, "run": 0}, {"run": 5}, "x"): refused(w.planned, {"date": "2026-12-26", "sport": "Run", "title": "x", "steps": bad})
    x = magni.garmin_workout("x", steps)["workoutSegments"][0]["workoutSteps"]
    assert [s["stepOrder"] for s in (x[0], x[1], *x[1]["workoutSteps"], x[2])] == [1, 2, 3, 4, 5] and x[1]["numberOfIterations"] == 5 and x[1]["workoutSteps"][1]["endConditionValue"] == 60
    x = magni.garmin_workout("x", {"warm": 0, "run": 30, "walk": 0, "times": 1, "cool": 0})["workoutSegments"][0]["workoutSteps"]
    assert [(s["stepOrder"], s["endConditionValue"]) for s in x] == [(1, 1800)]

    for f, bad in ((a.note, {"text": " "}), (a.planned, {"date": "2026-12-26", "sport": "Chess", "title": "x", "minutes": 30})): refused(f, bad)
    state = magni.build(store, TODAY)
    store.set("plan", {"id": "p", "date": str(TODAY), "status": "new", "session": magni.check_session(plan, list(demo.IDS), state)})

    # saving to Hevy: exactly once, and never silently twice
    Fake.fail = {"/v1/routines": 500}; assert "may or may not" in refused(a.save, "p") and store.get("plan")["status"] == "unsure"
    Fake.fail = {"/v1/routines": 403}; assert "4 routines" in refused(a.save, "p") and store.get("plan")["status"] == "new"
    Fake.fail = {}; Fake.log.clear(); a.save("p"); refused(a.save, "p")
    (sent,) = calls("/v1/routines")
    assert sent["routine"]["exercises"][0]["exercise_template_id"] == demo.IDS["Bench Press (Barbell)"] and len(sent["routine"]["exercises"][0]["sets"]) == 3
    assert store.get("plan")["status"] == "saved"

    # Hevy's export file, for people without Pro
    head = '"title","start_time","end_time","description","exercise_title","superset_id","exercise_notes","set_index","set_type","weight_kg","reps","distance_km","duration_seconds","rpe"\n'
    row = lambda name, kg, reps, day="18 Dec 2026", kind="normal", secs="": f'"Push, ""heavy""","{day}, 17:30","{day}, 18:30","","{name}",,"",0,"{kind}",{kg},{reps},,{secs},\n'
    text = "\ufeff" + head + row("Bench Press (Barbell)", 40, 8, kind="warmup") + row("Bench Press (Barbell)", 82.5, 5) + row("Pull Up (Assisted)", 20, 8) + row("Plank", "", "", secs=60) + row("Leg Curl (Machine)", 50, 10, "7 des. 2026")
    b = magni.App(magni.Store(":memory:"), today=lambda: TODAY); b.apis = lambda: (garmin, None); b.sync(); before = len(magni.build(b.store, TODAY)["sessions"])
    b.load(text); b.load(text)
    f = magni.build(b.store, TODAY)
    push = next(x for x in f["sessions"] if x["date"] == "2026-12-18")
    assert len(f["sessions"]) == before and push["name"] == 'Push, "heavy"' and push["source"] == "Hevy and Garmin", "importing twice, or beside the watch, adds no copies"
    assert f["maxes"] == {"Bench Press (Barbell)": 96.2, "Leg Curl (Machine)": 66.7} and dict(f["muscles"]) == {"lats": 1, "chest": 1, "abdominals": 1, "hamstrings": 1, "triceps": .5, "shoulders": .5, "biceps": .5, "upper_back": .5}
    b.load(head + row("Squat (Barbell)", 100, 5, "10 Dec 2026"))
    assert set(magni.build(b.store, TODAY)["maxes"]) == {"Leg Curl (Machine)", "Squat (Barbell)"}, "a new file replaces its own period and keeps older history"
    # nothing recent: show the latest period on record, but keep goals and recovery about today
    late = date(2027, 6, 1); o = magni.build(b.store, late); p = o["older"]
    assert not o["sessions"] and not o["lifts"] and o["readiness"]["score"] is None
    assert p["strength"]["until"] == "2026-12-10" and set(p["strength"]["lifts"]) == {"Leg Curl (Machine)", "Squat (Barbell)"} == set(o["maxes"])
    assert p["workouts"]["until"] == p["workouts"]["sessions"][0]["date"] == b.store.newest("garmin", "hevy")
    assert f["older"] == {"strength": None, "workouts": None, "recovery": None} == magni.build(magni.Store(":memory:"), late)["older"]
    assert p["recovery"]["until"] == b.store.newest("day") == p["recovery"]["nights"][-1]["date"] and p["recovery"]["readiness"]["score"]
    told = magni.brief(o); assert "2026-12-10" in str(told["older_training_nothing_since"]) and "'id'" not in str(told)
    town = [{**p["workouts"]["sessions"][0], "name": "Oslo - Run", "source": n} for n in ("Garmin", "Hevy and Garmin")]
    assert [x["name"] for x in magni.brief_sessions(town)] == [None, "Oslo - Run"], "Garmin names hold places and must not reach Claude"
    for wrong in ("", "hello", head, head + row("Squat (Barbell)", "nan", 5), head + row("Squat (Barbell)", 100, 5, "sometime")): refused(b.load, wrong)
    assert len(b.store.since("hevy", "2000-01-01")) == 2, "a bad file changes nothing"
    b.apis = lambda: (None, hevy); refused(b.load, text); Fake.events = []; b.sync()
    assert len(b.store.since("hevy", "2000-01-01")) == len(list(Fake.data.workouts())), "adding a key later replaces the file, without copies"

    # readiness: the night sets it, training drains it, rest brings it back
    nights = {str(TODAY - timedelta(i)): {"sleep": 8, "hrv": 60 + i % 3, "rhr": 50 + i % 2} for i in range(15)}
    hard = {"load": 160, "end": 1e6, "sport": "Hike", "date": str(TODAY), "name": "Oslo - Hike"}; after = lambda h, *s: magni.readiness(nights, TODAY, s, 1e6 + h * 3600)
    fresh = after(0); assert fresh["score"] == fresh["morning"] == magni.readiness(nights, TODAY)["score"] and fresh["drained_by"] == []
    assert after(0, hard)["score"] == fresh["score"] - 40 and after(12, hard)["score"] == fresh["score"] - 20 and after(0, hard)["morning"] == fresh["score"] and after(96, hard) == fresh
    assert after(0, hard)["level"] == "low" and after(0, hard)["drained_by"] == [{"sport": "Hike", "date": str(TODAY), "points": 40}], "no names: this goes to Claude"
    assert after(0, *[hard] * 9)["score"] == fresh["score"] - 60 and magni.readiness({}, TODAY, [hard], 1e6)["score"] is None

    # fatigue: hard sets and time on your legs add to it, and it halves every HALF hours
    hour, day0 = 3600, 1.79e9; main = lambda e: magni.shares(e["title"], {"Bench Press (Barbell)": "chest", "Mystery": "other"}[e["title"]])
    gym = lambda n, kind="normal", title="Bench Press (Barbell)", **k: {"id": "g", "name": "Push", "date": "2026-09-21", "type": "lift", "sport": "Strength", "secs": 3600, "load": 90, "end": day0, "exercises": [{"title": title, "sets": [["warmup", 40, 8, None]] + [[kind, 80, 5, None]] * n}], **k}
    tired = lambda sessions, hours=0: magni.fatigue(sessions, main, day0 + hours * hour); points = lambda *a: {m: o["points"] for m, o in tired(*a)["muscles"].items()}
    assert points([gym(8)]) == {"chest": 8, "triceps": 4, "shoulders": 4} and points([gym(8)], magni.HALF) == {"chest": 4, "triceps": 2, "shoulders": 2}, "warm-ups don't count, helpers get half"
    assert points([gym(8, "failure")])["chest"] == 10 and points([gym(0)]) == {} == points([gym(5, title="Mystery")]) and points([gym(8), gym(8)])["chest"] == 16
    assert magni.tired_now(tired([gym(8)])) == {"chest": {"level": "very tired", "hours_until_fresh": 72}, "triceps": {"level": "tired", "hours_until_fresh": 42}, "shoulders": {"level": "tired", "hours_until_fresh": 42}}
    assert magni.tired_now(tired([gym(8)], 73)) == {} and tired([gym(8)], 73)["muscles"]["chest"]["last"] == "2026-09-21", "a normal session is gone after three days"
    run = {**gym(0), "type": "run", "sport": "Run", "load": 160, "exercises": []}
    assert points([run])["calves"] == 8 and "chest" not in points([run]) and points([{**run, "load": 9000}])["calves"] == 20, "a forgotten watch has a ceiling"
    hike = {**run, "type": "other", "sport": "Hike", "load": 100}; flat, steep = points([{**hike, "up": None}]), points([{**hike, "up": 600}])
    assert flat["quadriceps"] == 4 and steep["quadriceps"] == 7 and steep["glutes"] == 6.5 and points([{**hike, "up": 9999}])["quadriceps"] == 14, "100 m of climbing is half a set for quads and glutes"
    assert points([{**hike, "sport": "Bike", "up": 600}]) == points([{**hike, "sport": "Bike"}]), "on a bike, heart rate already covers it"
    assert tired([gym(0, exercises=[])])["blind"] == "2026-09-21" and not tired([gym(0, exercises=[])], 80)["blind"] and not tired([gym(3), run])["blind"]
    assert "Push" not in str(magni.brief(f)["muscle_fatigue_now"])
    for name, helpers in (("Seated Leg Curl (Machine)", set()), ("Bicep Curl (Barbell)", {"forearms"}), ("Romanian Deadlift", {"glutes", "lower_back", "traps", "forearms"}), ("Reverse Fly", {"upper_back"}), ("Chest Fly (Machine)", set())):
        assert set(magni.shares(name, magni.guess(name)["muscle"])) - {magni.guess(name)["muscle"]} == helpers, name

    # workouts logged in Magni itself
    m = magni.App(magni.Store(":memory:"), today=lambda: TODAY); m.apis = lambda: (garmin, None); m.sync(); m.load(text)
    at = datetime(2026, 12, 18, 17, 32).astimezone().timestamp(); count = len(magni.build(m.store, TODAY)["all"])
    bench = lambda *sets: {"title": "Bench Press (Barbell)", "note": "Felt good", "sets": list(sets)}
    logged = lambda **k: {"id": "ab" * 12, "name": "Push", "note": "secret", "start": at, "end": at + 3300, "exercises": [bench(["warmup", 40, 8, None], ["normal", 85, 5, None])], **k}
    m.workout(logged()); m.workout(logged())
    f = magni.build(m.store, TODAY); push = next(x for x in f["all"] if x["id"] == "ab" * 12)
    assert len(f["all"]) == count and push["source"] == "Magni and Garmin" and push["vol"] == 425, "a retry adds no copy, and Magni's version replaces Hevy's"
    assert push["hr"] and f["last"]["Bench Press (Barbell)"] == "85 kg × 5" and f["exercises"]["Bench Press (Barbell)"]["last"] == [["warmup", 40, 8, None], ["normal", 85, 5, None]]
    m.load(text); assert len(m.store.since("magni", "0")) == 1, "a Hevy import leaves Magni's workouts alone"
    later = lambda i, *sets, **k: logged(id=f"{i:024x}", start=at + i * 86400, end=at + i * 86400 + 60, exercises=[bench(*sets)], **k)
    m.workout(later(2, ["normal", 90, 5, None])); m.workout(later(3, ["normal", 80, 5, None])); m.workout(later(1, ["normal", 92.5, 1, None]))
    prs = lambda: {x["id"][-1]: x["prs"] for x in magni.build(m.store, TODAY)["all"] if str(x["id"]).startswith("0" * 20)}
    assert prs() == {"1": [["Bench Press (Barbell)", "Heaviest", 92.5]], "2": [["Bench Press (Barbell)", "Estimated max", 105.0]], "3": []}, "records follow the dates, not the order of arrival"
    m.workout({"remove": f"{1:024x}"}); assert prs()["2"][0][1:] == ["Heaviest", 90]
    m.workout(later(4, ["normal", 60, 5, None], name="Edited")); m.workout(later(4, ["failure", 61, 6, None], name="Edited twice"))
    assert [x["name"] for x in magni.build(m.store, TODAY)["log"]][0] == "Edited twice"
    # workouts saved for later count for nothing until they're done
    before = magni.build(m.store, TODAY); later_ = {"id": "aa" * 12, "name": "Lift A", "exercises": [{"title": "Pull Up", "sets": [["normal", None, 5, None]] * 3}, {"title": "Sled push", "type": "duration", "muscle": "quadriceps", "sets": [["normal", None, None, None]]}]}
    m.saved(later_); after_ = magni.build(m.store, TODAY); assert [w["name"] for w in after_["saved"]] == ["Lift A"] and after_["log"] == before["log"] and after_["muscles"] == before["muscles"] and after_["exercises"]["Sled push"]["muscle"] == "quadriceps"
    m.saved({**later_, "name": "Lift A2"}); m.saved({**later_, "id": "ab" * 12, "name": "Lift B"}); assert [w["name"] for w in m.store.get("saved")] == ["Lift A2", "Lift B"], "saving again replaces it"
    for bad in ({"id": "x"}, {"name": ""}, {"exercises": []}, {"exercises": [{"title": "Pull Up", "sets": [["normal", -5, 5, None]]}]}): refused(m.saved, {**later_, **bad})
    m.saved({"remove": "aa" * 12}); m.saved({"remove": "ab" * 12}); assert m.store.get("saved") == []
    lib = magni.LIBRARY; muscles = {x for x, _ in magni.MUSCLES}
    assert len({n.lower() for n in lib}) == len(lib) > 80 and all(t["type"] in magni.KINDS and {t["muscle"], *t["helps"]} <= muscles and t["muscle"] not in t["helps"] for t in lib.values())
    empty = magni.build(magni.Store(":memory:"), TODAY); assert set(empty["exercises"]) == set(lib) and not empty["muscles"] and not any(x["date"] for x in empty["exercises"].values()), "a new Magni has exercises to pick from"
    hang = {"title": "Dead hang", "type": "duration", "muscle": "forearms", "sets": [["normal", None, None, 45]]}
    m.workout(logged(id="cd" * 12, start=at + 3 * 86400 + 9000, end=at + 3 * 86400 + 9600, exercises=[hang])); f = magni.build(m.store, TODAY)
    assert f["exercises"]["Dead hang"]["timed"] and dict(f["muscles"])["forearms"] == 1 and "Dead hang" not in f["maxes"]
    m.store.set("templates", {"x1": {"title": "Bench Press (Barbell)", "type": "weight_reps", "muscle": "chest"}}); f = magni.build(m.store, TODAY)
    assert f["exercises"]["Dead hang"]["muscle"] == "forearms" and dict(f["muscles"])["chest"], "new Hevy ids don't break exercises already logged"
    # muscles you choose yourself beat the guess, for new and existing exercises
    carry = {"title": "Bag carry", "type": "duration", "muscle": "forearms", "helps": ["traps", "abdominals", "traps", "forearms"], "sets": [["normal", None, None, 45]]}
    m.workout(logged(id="ce" * 12, start=at + 3 * 86400 + 9700, end=at + 3 * 86400 + 9900, exercises=[carry])); g = magni.build(m.store, TODAY); count = lambda s, k: dict(s["muscles"]).get(k, 0)
    assert g["exercises"]["Bag carry"]["helps"] == ["traps", "abdominals"] and count(g, "traps") - count(f, "traps") == .5 and count(g, "forearms") - count(f, "forearms") == 1
    assert g["exercises"]["Bench Press (Barbell)"]["helps"] == ["triceps", "shoulders"], "still judged by name"
    m.muscles({"title": "Bench Press (Barbell)", "muscle": "triceps", "helps": []}); h = magni.build(m.store, TODAY)
    assert h["exercises"]["Bench Press (Barbell)"]["helps"] == [] and count(h, "chest") < count(g, "chest") and not count(h, "shoulders") and h["maxes"] == g["maxes"], "logged workouts are counted again"
    for bad in ({"title": "Nope"}, {"muscle": "tail"}, {"helps": ["tail"]}, {"helps": "traps"}, {"helps": [[]]}, {"title": []}): refused(m.muscles, {"title": "Bag carry", "muscle": "chest", "helps": [], **bad})
    m.workout({"remove": "ce" * 12}); m.muscles({"title": "Bench Press (Barbell)", "muscle": "chest"})
    assert "Dead hang" in refused(lambda: magni.routine({"title": "", "why": "", "exercises": [{"exercise": "Dead hang"}]}, m.store.get("templates")))
    told = json.dumps(magni.brief(f)); assert "Edited twice" in told and "secret" not in told and "Felt good" not in told
    kept = len(m.store.since("magni", "0")); one = ["normal", 80, 5, None]
    for bad in ({"id": "../x"}, {"id": None}, {"name": " "}, {"start": at + 9e4}, {"end": at + 9e5}, {"start": float("nan")}, {"start": "x"}, {"end": 9e11, "start": 9e11 - 5}, {"exercises": []}, {"exercises": "x"}, {"exercises": [bench()]},
                {"exercises": [bench(["normal", -1, 5, None])]}, {"exercises": [bench(["normal", float("nan"), 5, None])]}, {"exercises": [bench(["normal", 80, 5.5, None])]}, {"exercises": [bench(["normal", 80, True, None])]},
                {"exercises": [bench(["normal", 80, None, None])]}, {"exercises": [bench(["best", 80, 5, None])]}, {"exercises": [bench(["normal", 80, 5])]}, {"exercises": [{"title": "", "sets": [one]}]},
                {"exercises": [{"title": "New", "type": "magic", "muscle": "chest", "sets": [one]}]}, {"exercises": [{"title": "New", "type": "duration", "muscle": [], "sets": [one]}]}, {"note": 5}, {"note": "x" * 2001}):
        refused(m.workout, logged(**{"id": "ef" * 12, **bad}))
    assert len(m.store.since("magni", "0")) == kept and "New" not in magni.build(m.store, TODAY)["exercises"], "a bad workout changes nothing"
    late = magni.build(m.store, date(2027, 8, 1)); assert late["older"]["strength"]["until"] == "2026-12-22" and late["log"]

    # the web server refuses other sites
    site, base = serve(magni.handler(demo.app(TODAY)))
    def hit(path, data=None, **headers):
        r = urllib.request.Request(base + path, data and json.dumps(data).encode(), {k.replace("_", "-"): v for k, v in headers.items()})
        try: return urllib.request.urlopen(r).status
        except urllib.error.HTTPError as e: return e.code
    js = {"Content_Type": "application/json"}
    assert hit("/api/state") == 200 and hit("/api/state", Host="evil.example") == 403 and hit("/settings.env") == 404 and hit("/api/track/1") == 400 and hit("/api/track/1", Host="evil.example") == 403 and hit("/api/track/x") == 404 and hit("/api/map/norway/99/1/1") == 404 and hit("/api/map/norway/3/1/1", Host="evil.example") == 403 and hit("/../settings.env") == 404
    assert hit("/api/sync", {"a": 1}, **js) == 200 and hit("/api/sync", {"a": 1}, Origin="https://evil.example", **js) == 403
    port = base.rsplit(":", 1)[1]
    assert hit("/api/sync", {"a": 1}, Origin=base, **js) == 200 and hit("/api/sync", {"a": 1}, Origin="http://127.0.0.1:1", **js) == 403, "not another program on the same machine"
    assert hit("/api/state", Host="100.64.0.9:4747") == 403 and hit("/api/state", Host="localhost.evil.example:" + port) == 403
    magni.NAMES.add("100.64.0.9")
    assert hit("/api/state", Host="100.64.0.9:4747") == 200 and hit("/api/sync", {"a": 1}, Host="100.64.0.9:4747", Origin="http://100.64.0.9:4747", **js) == 200
    big = {"id": "ab" * 12, "name": "Big", "start": 1.79e9, "end": 1.79e9 + 3600, "exercises": [{"title": "Plank", "note": "x" * 300, "sets": [["normal", None, None, 60]] * 40}] * 30}
    assert hit("/api/workout", big, **js) == 200 and hit("/api/workout", {**big, "exercises": []}, **js) == 400 and hit("/api/workout", big, Origin="https://evil.example", **js) == 403
    with urllib.request.urlopen(base + "/sw.js") as r: assert "javascript" in r.headers["Content-Type"] and "worker-src 'self'" in r.headers["Content-Security-Policy"]
    assert hit("/api/sync", {"a": 1}, Content_Type="text/plain") == 400 and hit("/api/goal", [1], **js) == 400

    # the settings file is private
    with tempfile.TemporaryDirectory() as d:
        import importlib; importlib.reload(magni); magni.SETTINGS = Path(d) / "settings.env"
        assert magni.settings()["HEVY_KEY"] == "" and magni.SETTINGS.stat().st_mode & 0o777 == 0o600
    print("all checks passed")


main()
