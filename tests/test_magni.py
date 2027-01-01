"""Run with: .venv/bin/python tests/test_magni.py   (uses fake Garmin and Claude servers; never touches your accounts)"""
import json, os, re, sys, tempfile, threading, urllib.error, urllib.request
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
import demo, magni, mimir, training
import garmin as garmin_, muscles as muscles_, places as places_, store as store_  # the plain names are used for other things below

TODAY = date(2026, 12, 23)


def serve(h):
    s = ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s, f"http://127.0.0.1:{s.server_port}"


class Fake(BaseHTTPRequestHandler):
    """Garmin and Claude in one, over real HTTP."""
    data, log, tokens, fail, claude = demo.Demo(TODAY), [], 0, {}, None

    def log_message(self, *a): pass

    def send(self, status, body=""):
        body = body if isinstance(body, bytes) else (body if isinstance(body, str) else json.dumps(body)).encode()
        self.send_response(status); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        path, _, q = self.path.partition("?")
        p = dict(urllib.parse.parse_qsl(q)); Fake.log.append((path, p))
        if path in Fake.fail: return self.send(Fake.fail[path])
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
        if self.path.startswith("/v1/messages"): return self.send(200, Fake.claude.pop(0) if isinstance(Fake.claude, list) else Fake.claude)
        self.send(201, {})


def refused(f, *a):
    try: f(*a)
    except store_.Problem as e: return str(e)
    raise AssertionError("should have been refused")


def calls(path): return [b for p, b in Fake.log if p.startswith(path)]


def main():
    # maths
    assert training.epley(100, 1) == 100 and round(training.epley(80, 6)) == 96
    assert round(training.forecast([None, 10, 11, 12, 13], 4), 6) == 4 and training.forecast([1, 2, 3], 4) is None
    assert training.mmss(2999.7) == "50:00" and training.mmss(5400) == "1:30:00"
    g = lambda start, end, kind="lift": {"type": kind, "start": start, "end": end, "hr": 110}
    h = {"type": "lift", "start": 0, "end": 3600}
    assert [s["source"] for s in training.merge([g(300, 3900)], [h])] == ["Hevy and Garmin"]
    assert len(training.merge([g(3500, 7000)], [h])) == 2 and len(training.merge([g(300, 3900, "run")], [h])) == 2
    assert training.readiness({}, TODAY)["score"] is None

    # full sync over HTTP
    fake, url = serve(Fake)
    store = store_.Store(":memory:")
    garmin = garmin_.Garmin("garmin-key", url)
    def imported(store, *workouts):  # history brought in from Hevy before Magni stopped talking to it
        with store.tx():
            for x in workouts: store.put("hevy", x)
    garmin_.sync_garmin(store, garmin, TODAY); imported(store, *Fake.data.workouts())
    s = training.build(store, TODAY)
    lifts = [x for x in s["sessions"] if x["type"] == "lift"]
    assert len(lifts) == len(list(Fake.data.workouts())) and all(x["source"] == "Hevy and Garmin" for x in lifts), "gym sessions count once"
    assert s["readiness"]["level"] == "good" and s["readiness"]["hrv"] == 58 and s["nights"][-1]["sleep"] == 7.4
    bench = s["lifts"]["Bench Press (Barbell)"]
    assert 83 < bench[0] < 86 and 90 < bench[10] < 92, bench
    n = len(s["sessions"])

    # second sync: short window, no duplicates, expired token renewed, and imported history left alone
    garmin.token = "expired"; Fake.log.clear()
    garmin_.sync_garmin(store, garmin, TODAY)
    s2 = training.build(store, TODAY)
    assert len(calls("/activitylist")) == 2 and len(calls("/sleep-service")) == 1, "one retry with a new token, then a short window"
    assert calls("/activitylist")[0]["startDate"] == "2026-12-16"
    assert s2["sessions"] == s["sessions"] and len(s2["sessions"]) == n

    # a brief Garmin outage is retried, a wrong key is not
    real, codes = garmin_.http, [504, 503]
    def flaky(*args):
        if codes: raise garmin_.HttpFail(codes.pop(0))
        return real(*args)
    garmin_.http, garmin.pause = flaky, 0
    try:
        garmin.get("/usersummary-service/v2/dailysummaries", startDate=TODAY, endDate=TODAY); assert not codes
        codes[:] = [401, 504]; fresh = garmin_.Garmin("k"); fresh.pause = 0
        try: fresh.get("/x"); assert False
        except garmin_.HttpFail as e: assert e.status == 401 and codes == [504]
    finally: garmin_.http = real

    # a failed sync keeps history and says why
    a = magni.App(store, today=lambda: TODAY); a.api = lambda: garmin
    Fake.fail = {"/usersummary-service/v2/dailysummaries": 429}; a.sync()
    assert "too many" in a.errors["Garmin"] and len(training.build(store, TODAY)["sessions"]) == n
    Fake.fail = {}; a.sync(); assert not a.errors
    assert a.state()["latest"]["garmin"] and store_.Store(":memory:").newest("garmin", "day") is None

    # the wider pages
    w = training.build(store, TODAY); long = next(x for x in w["all"] if x["sport"] == "Run" and x["km"] > 10)
    t = a.track(str(long["gid"])); Fake.log.clear(); assert a.track(str(long["gid"])) == t and not Fake.log, "fetched once, then kept"
    assert abs(sum(k["km"] for k in t["splits"]) - long["km"]) < .1 and 200 < len(t["points"]) <= 241 and t["drift"] > 0
    assert abs(sum(k["pace"] * k["km"] for k in t["splits"]) - long["secs"]) < 15
    refused(a.track, "999")
    r = t["route"]; assert 200 < len(r) <= 1201 and all(59.9 < p[1] < 60.1 and 10.5 < p[2] < 10.9 for p in r) and r[-1][0] == t["points"][-1][0] and r == sorted(r)
    with store.tx(): store.put("track", {k: v for k, v in t.items() if k != "route"})
    assert a.track(str(long["gid"])) == t, "recordings saved before the map are fetched again"
    with store.tx(): store.put("track", {k: v for k, v in t.items() if k != "route"})
    a.api = lambda: None; assert "route" not in a.track(str(long["gid"])), "and still open when Garmin can't be reached"
    a.api = lambda: garmin; a.track(str(long["gid"]))

    # hills come from the full recording: flat, 60 m up at 2 m/s, flat, 40 m down at 10 m/s with 5 s at 15 m/s, flat
    rows, far, high = [], 0, 100
    for secs, speed, rise in ((300, 3, 0), (300, 2, .2), (300, 3, 0), (20, 10, -1), (5, 15, -1), (15, 10, -1), (300, 3, 0)):
        for _ in range(secs):
            far, high = far + speed, high + rise; rows.append((len(rows), far, 140, high + len(rows) % 2, None))
    up, down = garmin_.track(rows)["hills"]
    assert (up["way"], down["way"]) == ("up", "down") and 54 <= up["height_m"] <= 62 and 36 <= down["height_m"] <= 42, (up, down)
    assert abs(up["average_kmh"] - 7.2) < .3 and 36 <= down["average_kmh"] <= 41 and down["top_kmh"] == 54 and abs(down["at_km"] - 2.4) < .1, (up, down)
    jump = [(c + 60 * (c > 700), d + 500 * (c > 700), *x) for c, d, *x in rows]
    assert garmin_.track(jump)["top_kmh"] == 54, "distance covered while the watch was silent is not speed"
    assert garmin_.track([(i, i * 3, 140, None, None) for i in range(600)])["hills"] == [], "no height, no hills"
    with store.tx(): store.put("track", {k: v for k, v in t.items() if k != "hills"})
    assert a.track(str(long["gid"])) == t, "recordings saved before the hills are fetched again"

    # Magni's own names
    run = lambda km, *zones, hr=150: places_.named({"id": 1, "sport": "Run", "km": km, "hr": hr, "zones": zones, "name": "Oslo - Base"}, {})["name"]
    assert [run(3.2, 20, 70, 10, 0, 0), run(8.1, 5, 45, 50, 0, 0), run(5, 0, 1, 18, 74, 7), run(4, 0, 0, 0, 0, 0), run(.6, 1, 0, 0, 0, 0, hr=None)] == ["3 km easy", "8 km steady", "5 km hard", "4 km run", "0.6 km run"]
    trip = lambda sport, **k: places_.named({"id": 7, "sport": sport, "km": 9, "name": "Tokke Other"}, k)["name"]
    assert [trip("Ski", **{"7": "Fiskarmo"}), trip("Hike", **{"7": "Fiskarmo"}), trip("Ski", **{"7": ""}), trip("Hike"), trip("Bike", **{"7": "Fiskarmo"})] == ["Fiskarmo fjellski", "Fiskarmo hike", "Tokke Other", "Tokke Other", "Tokke Other"]
    out = [[i, 60 + i / 1000, 8.0] for i in range(31)]; back = [[60 - i, lat, lon] for i, lat, lon in out[-2::-1]]  # 3.3 km north and home again
    ways = lambda peak, route: {"route": route, "points": [[p[0], 0, 120, 1, 900 - abs(p[0] - peak)] for p in route]}
    assert places_.turning_points(ways(30, out + back)) == [(60.03, 8.0)] * 2 and places_.turning_points(ways(15, out + back)) == [(60.03, 8.0), (60.015, 8.0)]
    assert places_.turning_points(ways(0, out + back)) == [(60.03, 8.0), None] and places_.turning_points(ways(4, (out + back)[:5] + back[-4:])) == [None, None], "nothing near home is looked up"
    assert places_.turning_points(ways(30, out)) == [(60.015, 8.0), None], "a one-way trip may end at home"
    near = lambda m, kind, name, **k: {"meterFraPunkt": m, "navneobjekttype": kind, "stedstatus": "aktiv", "stedsnavn": [{"skrivemåte": name, "navnestatus": "hovednavn", "språk": "Norsk"}], **k}
    maps, asked, real = {}, [], places_.http
    def kartverket(method, url, headers):
        q = dict(urllib.parse.parse_qsl(url.partition("?")[2])); asked.append(url); return json.dumps({"navn": maps.get(q["nord"], [])}).encode()
    places_.http = kartverket
    try:
        maps["60.03"] = [near(140, "Dal", "Dalen"), near(300, "Seter/støl", "Fiskarmo"), near(2, "Adressenavn", "Vegen"), near(9, "Gard", "Gone", stedstatus="relikt")]
        assert places_.place(ways(30, out + back)) == "Fiskarmo" and len(asked) == 1, "a farm says more than a valley or a road"
        assert (maps["60.03"].append(near(20, "Rygg", "Ryggen")) or places_.place(ways(30, out + back))) == "Ryggen", "unless the other is much closer"
        maps["60.03"].pop(); maps["60.015"] = [near(40, "Fjell", "Toppen")]; assert places_.place(ways(15, out + back)) == "Toppen", "a summit wins"
        maps["60.015"] = [near(400, "Fjell", "Toppen")]; assert places_.place(ways(15, out + back)) == "Fiskarmo", "but only when you were on it"
        maps.clear(); assert places_.place(ways(30, out + back)) == "" and places_.place({"route": [], "points": []}) == ""

        # a few trips are looked up per sync, once each, and a failure is tried again
        b = magni.App(store_.Store(":memory:"), today=lambda: TODAY); maps["60.03"] = [near(5, "Gard", "Garden")]
        with b.store.tx():
            for i in range(1, 6):
                b.store.put("garmin", {"sport": "Hike", "id": i, "date": f"2026-12-0{i}"})
                if i != 4: b.store.put("track", {"id": i, "date": f"2026-12-0{i}", **ways(30, out + back)})
        def gone(gid, known): raise magni.NoRecording("none")
        def down(gid, known): raise store_.Problem("later")
        b.fetch_track = down; b.find_places(); assert b.store.get("places") == {"5": "Garden"}
        b.fetch_track = gone; b.find_places(); assert b.store.get("places") == {"5": "Garden", "4": "", "3": "Garden", "2": "Garden"}
        b.find_places(); asked.clear(); b.find_places(); assert len(b.store.get("places")) == 5 and not asked
    finally: places_.http = real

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
    try: garmin_.read_fit(b"\x0c" + b"x" * 40)
    except AssertionError: pass
    else: raise SystemExit("a file that isn't FIT must be refused")
    assert training.load({"secs": 3600}) == 120 and training.load({"secs": 3600, "hr": 120, "zones": [600, 1200, 0, 0, 60]}) == 70
    sent = lambda kind, name: garmin_.garmin_item({"activityId": 1, "activityName": name, "activityType": {"typeKey": kind}, "startTimeLocal": "2026-12-20 10:00:00", "startTimeGMT": "2026-12-20 09:00:00", "duration": 3600, "distance": 20000, "elevationGain": 900})
    assert [sent(*x)["sport"] for x in (("other", "Tokke Cross-country"), ("other", "Tokke Cross Country"), ("other", "Skien Other"), ("running", "Cross-country"), ("other", "Tokke Slalom"), ("resort_skiing", "Tokke"))] == ["Ski", "Ski", "Other", "Run", "Slalom", "Slalom"]
    ski = {**sent("other", "Tokke Cross-country"), "load": 120}
    assert {"triceps", "lats", "quadriceps", "lower_back"} <= training.fatigue([ski], None, ski["end"])["muscles"].keys(), "a ski trip from the watch's own copy of Other tires the muscles"
    down = {**sent("other", "Tokke Slalom"), "load": 120}; hit = training.fatigue([down], None, down["end"])["muscles"]
    assert "quadriceps" in hit and "lats" not in hit and not down["km"] and not down["up"] and ski["km"] == 20 and ski["up"] == 900, "the lift's distance and climb don't count"
    fake_day = lambda d, **k: {"date": d, "secs": 3600, "sport": "Run", "type": "run", "vol": 0, "km": 5, **k}
    y = training.year_review([fake_day("2025-12-31"), fake_day("2026-01-01"), fake_day("2026-01-02", km=9), fake_day("2026-01-02"), fake_day("2026-03-05")])
    assert y["2026"]["streak"] == (2, "2026-01-02") and y["2026"]["count"] == 4 and y["2026"]["far"][1] == 9 and y["2026"]["months"][:3] == [3, 0, 1] and y["2025"]["hours"] == 1
    c = training.shape_curve([{"date": str(TODAY - timedelta(i)), "load": 50} for i in range(200)], TODAY)
    assert c[-1]["fatigue"] == 50 and 48 < c[-1]["fitness"] < 50 and len(c) == 42
    assert dict(w["races"]["times"])["5K"] < dict(w["races"]["times"])["10K"] and w["zones"][-1] == 195 and w["weights"][-1] == ("2026-12-23", 79.4) and w["vo2"][-1] == ("2026-12-21", 48.6) and len(w["vo2"]) == 22

    one = lambda i, d, **b: {"id": i, "date": d, "type": "run", "best": b}
    r = training.records([one(1, "2025-09-13", **{"5": 1744, "21.0975": 7630}), one(2, "2026-05-27", **{"5": 1540, "10": None}), {"id": 3, "date": "2026-01-01", "type": "lift"}])
    assert r == [["1K", None, None, None], ["5K", 1540, "2026-05-27", 2], ["10K", None, None, None], ["Half marathon", 7630, "2025-09-13", 1], ["Marathon", None, None, None]]
    assert mimir.brief(w)["best_times_ever"][0]["distance"] == "1K"

    # a watch that was away for months: go back to its last day, not just a week
    late_store = store_.Store(":memory:"); late_store.set("garmin_day", "2026-12-23"); late_store.set("garmin_shape", garmin_.SHAPE)
    with late_store.tx(): late_store.put("day", {"id": "2026-10-13", "date": "2026-10-13", "rhr": 50})
    Fake.log.clear(); garmin_.sync_garmin(late_store, garmin, TODAY); assert calls("/activitylist")[0]["startDate"] == "2026-10-06"
    late_store.set("garmin_shape", 1); Fake.log.clear(); garmin_.sync_garmin(late_store, garmin, TODAY); assert calls("/activitylist")[0]["startDate"] == "2010-01-01" and calls("/usersummary-service")[0]["startDate"] == "2025-12-24"

    # goals
    a.goal({"kind": "lift", "exercise": "Bench Press (Barbell)", "to": 100, "by": "2027-06-01"}); a.goal({"kind": "run", "km": 10, "to": 2400, "by": "2027-02-28"})
    up, down = training.build(store, TODAY)["goals"]
    assert up["ok"] is True and down["ok"] is False and 0 < up["pct"] < 1 and store.get("goals")[0]["from"] == bench[0]
    for bad in ({}, {"kind": "lift", "exercise": "x", "to": float("nan"), "by": "2027-06-01"}, {"kind": "weekly", "to": 99}, {"kind": "run", "km": 7, "to": 2400, "by": "2027-06-01"},
                {"kind": "run", "km": 10, "to": 2400, "by": "2020-01-01"}): refused(a.goal, bad)

    # Mimir
    plan = {"title": "Upper", "minutes": 45, "why": "Because.", "exercises": [{"exercise": "Bench Press (Barbell)", "sets": 3, "reps": 5, "seconds": None, "weight_kg": 80, "rest_seconds": 120, "note": "Easy"}]}
    def says(out, stop="end_turn"):
        if "reply" in out: out = {"week": None, "moves": [], **out}
        Fake.claude = {"id": "m", "type": "message", "role": "assistant", "model": mimir.MODEL, "stop_reason": stop, "stop_sequence": None,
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
        assert "Bench Press (Barbell)" in sent and not any(x in sent for x in ("garmin-key", "claude-key", "demo-2026"))
        assert a.chat[-1]["planned"] and training.build(store, TODAY)["plan"]["session"]["exercises"][0]["last"]
        says({"reply": "No.", "session": {**plan, "exercises": [{**plan["exercises"][0], "weight_kg": 5000}]}}); refused(a.ask, "x")
        says({"reply": "", "session": None}, "refusal"); assert "declined" in refused(a.ask, "x")
        says({"reply": "", "session": None}, "schema_enforcement_failed"); refused(a.ask, "x")
        assert len(a.chat) == 2, "failed answers leave no trace"

        # Mimir opens workouts itself when a question needs more than the summary
        says({"reply": "About 12 km/h.", "session": None}); final = Fake.claude
        def looks(first, last, n=1): return {**final, "stop_reason": "tool_use", "content": [{"type": "tool_use", "id": f"t{i}", "name": "look_up_workouts", "input": {"from": first, "to": last}} for i in range(n)]}
        def told_after(*steps):
            Fake.claude = [*steps, final]; a.ask("How fast?"); assert a.chat.pop()["text"] == "About 12 km/h."; a.chat.pop(); assert Fake.claude == []
            return calls("/v1/messages")[-1]["messages"]
        *_, asked_for, results = told_after(looks(long["date"], long["date"], 2))
        assert [c["id"] for c in asked_for["content"]] == [c["tool_use_id"] for c in results["content"]] == ["t0", "t1"]
        seen = json.loads(results["content"][0]["content"])["workouts"][0]
        rows = seen["through_the_workout"]["rows"]
        assert len(t["points"]) > 80 >= len(rows) > 40 and rows[-1][1] == round(t["points"][-1][1] / 1000, 2) and seen["hills"] == t["hills"] and len(seen["kilometres"]) == len(t["splits"]) and seen["sport"] == "Run"
        assert not any(x in json.dumps(seen) for x in ("route", str(t["route"][0][1]), str(long["gid"]), "Long run")), "no places, ids or Garmin names"
        assert mimir.thin([[60, 100, 100, 1.67, 5], [120, 300, 120, 3.33, 6], [180, 600, None, 5, 7]], 2) == [[2.0, 0.3, 110, 9.0, 6], [3.0, 0.6, None, 18.0, 7]] and mimir.thin([]) == []
        first, again = calls("/v1/messages")[-2:]
        assert first["system"] == again["system"] and first["tools"] == again["tools"] and again["messages"][:len(first["messages"])] == first["messages"], "the second call repeats the first, or the cache is no use"
        assert again["system"][0]["cache_control"] == again["cache_control"] == {"type": "ephemeral"}
        gymday = next(x for x in w["all"] if x["sets"])
        opened = json.loads(told_after(looks(gymday["date"], gymday["date"]))[-1]["content"][0]["content"])["workouts"]
        assert any("kg" in e["sets"][0] for x in opened for e in x.get("exercises", [])), "every set, not only the best"
        wide = json.loads(told_after(looks("2020-01-01", "2030-01-01"))[-1]["content"][0]["content"])
        assert len(wide["workouts"]) == min(200, len(w["all"])) and "fewer days" in wide["note"] and "hills" not in str(wide["workouts"])
        assert "No workouts" in told_after(looks("2001-01-01", "2001-01-01"))[-1]["content"][0]["content"]
        fetch, a.track = a.track, lambda gid: (_ for _ in ()).throw(store_.Problem("Garmin is down."))
        assert "Garmin is down." in told_after(looks(long["date"], long["date"]))[-1]["content"][0]["content"], "the rest is still told"
        a.track = fetch
        Fake.claude = [looks("2001-01-01", "2001-01-01")] * 9; before = len(calls("/v1/messages")); refused(a.ask, "x")
        assert len(calls("/v1/messages")) - before == mimir.ROUNDS and calls("/v1/messages")[-1]["tool_choice"] == {"type": "none"}, "it can't look forever"
        assert calls("/v1/messages")[-1]["model"] == mimir.MODEL, "questions use the cheaper model"

        # one plan: a gym session lives in its calendar entry
        gym = lambda: [(p["date"], p["title"], p["minutes"], "session" in p, p.get("by")) for p in store.since("planned", TODAY) if p["sport"] == "Strength"]
        lift = lambda d, title: {"date": str(d), "sport": "Strength", "title": title, "minutes": 60}
        today, later = str(TODAY), str(TODAY + timedelta(2))
        assert gym() == [(today, "Upper", 45, True, "Mimir")], "a session shows up in the calendar"
        says({"reply": "", "session": plan}); a.ask("Again"); assert len(gym()) == 1, "a new session replaces the old one"
        says({"reply": "", "session": None, "week": [lift(TODAY, "upper"), lift(later, "Lower")]}); a.ask("Plan my week")
        assert gym() == [(today, "upper", 45, True, "Mimir"), (later, "Lower", 60, False, "Mimir")], "a new week keeps today's exercises"
        a.planned({"move": store.since("planned", TODAY)[0]["id"], "date": later})
        assert training.build(store, TODAY)["plan"] is None and training.build(store, TODAY + timedelta(2))["plan"]["session"], "exercises move with the session"
        says({"reply": "", "session": plan, "week": [lift(TODAY, "Legs")]}); a.ask("Both"); assert gym() == [(today, "Upper", 45, True, "Mimir")]
        says({"reply": "", "session": None, "week": [lift(TODAY, "Legs")]}); a.ask("Legs instead"); assert gym() == [(today, "Legs", 60, False, "Mimir")], "other exercises don't stay under a new title"
        full = {**lift(later, "Lower"), "why": "Fresh legs.", "exercises": plan["exercises"]}
        says({"reply": "", "session": None, "week": [lift(TODAY, "Legs"), full]}); a.ask("Plan my week")
        assert gym()[1] == (later, "Lower", 60, True, "Mimir") and training.build(store, TODAY + timedelta(2))["plan"]["session"]["why"] == "Fresh legs.", "a week comes with its exercises"
        assert mimir.brief(training.build(store, TODAY))["planned_sessions"][1]["exercises"] == ["Bench Press (Barbell): 3 x 5 at 80 kg"]
        says({"reply": "", "session": None, "week": [{**full, "exercises": [{**plan["exercises"][0], "weight_kg": 5000}]}]}); refused(a.ask, "x"); assert len(gym()) == 2, "one bad session and the old week stays"
        says({"reply": "", "session": None, "week": [lift(TODAY, "Legs"), {**full, "exercises": [{**plan["exercises"][0], "sets": 4}]}]}); a.ask("One more set")
        assert store.since("planned", later)[0]["session"]["exercises"][0]["sets"] == 4, "new exercises replace the old ones"
        a.planned({"remove": store.since("planned", later)[0]["id"]})
        a.planned({"remove": store.since("planned", TODAY)[0]["id"]}); a.planned(lift(TODAY, "Mine")); says({"reply": "", "session": plan}); a.ask("Fill mine in")
        assert gym() == [(today, "Upper", 45, True, None)], "your own entry is filled in, and stays yours"
        a.planned({"remove": store.since("planned", TODAY)[0]["id"]}); assert training.build(store, TODAY)["plan"] is None, "removing it removes the exercises"

        # moving and removing, yours too, when you ask
        a.planned(lift(later, "Lift B")); says({"reply": "", "session": plan, "moves": [{"date": later, "title": "Lift B", "to": today}]}); a.ask("Move Lift B to today, without deadlifts")
        assert gym() == [(today, "Upper", 45, True, None)] and a.chat[-1]["week"], "moved and changed, never doubled"
        says({"reply": "", "session": None, "moves": [{"date": today, "title": "upper", "to": later}]}); a.ask("Back again")
        assert gym() == [(later, "Upper", 45, True, None)], "a move keeps the exercises"
        lost = {"date": later, "title": "Upper", "to": None}
        for wrong in ({**lost, "title": "Nope"}, {**lost, "to": "2026-12-20"}, {**lost, "to": "soon"}):
            says({"reply": "", "session": None, "moves": [lost, wrong] if wrong["title"] == "Nope" else [wrong]}); refused(a.ask, "x"); assert len(gym()) == 1, "all or nothing"
        says({"reply": "", "session": None, "moves": [lost]}); a.ask("Remove it"); assert gym() == []
        a.chat = a.chat[:2]

        # plans and notes
        a.planned({"date": "2026-12-26", "sport": "Hike", "title": "With friends", "minutes": 120})
        run = lambda d: {"date": d, "sport": "Run", "title": "Easy", "minutes": 40}
        kept = lambda: [(p["date"], p["title"]) for p in training.build(store, TODAY)["planned"]]
        says({"reply": "Ok.", "session": None, "week": [run("2026-12-24"), run("2026-12-27")]}); a.ask("Plan my week")
        says({"reply": "Ok.", "session": None, "week": [run("2026-12-25")]}); a.ask("Change it")
        assert kept() == [("2026-12-25", "Easy"), ("2026-12-26", "With friends")], "a new plan replaces Mimir's own, never yours"
        assert [(p["title"], p.get("their_own")) for p in mimir.brief(training.build(store, TODAY))["planned_sessions"]] == [("Easy", None), ("With friends", True)], "Mimir is told which are yours"
        says({"reply": "Ok.", "session": None, "week": [run("2026-12-25"), run("2026-12-26"), {**run("2026-12-26"), "sport": "Hike", "title": "Shorter hike"}]}); a.ask("Shorten the hike")
        assert sorted(kept()) == [("2026-12-25", "Easy"), ("2026-12-26", "Easy"), ("2026-12-26", "Shorter hike")], "a new version takes the place of yours, never beside it"
        a.planned({"date": "2026-12-26", "sport": "Hike", "title": "With friends", "minutes": 120}); says({"reply": "Ok.", "session": None, "week": [run("2026-12-25")]}); a.ask("Back again")
        for wrong in ("2026-12-20", "2028-01-01", "soon"):
            says({"reply": "", "session": None, "week": [run(wrong)]}); refused(a.ask, "x")
        assert len(kept()) == 2
        a.note({"text": "Bad left knee"})
        told = mimir.brief(training.build(store, TODAY))
        assert told["asked_you_to_remember"] == ["Bad left knee"]
        assert "weight" not in str(told).replace("weight_kg", ""), "body weight stays here"

        # Sunday evening: next week is planned without asking
        sunday = date(2026, 12, 27); w = magni.App(store_.Store(":memory:"), today=lambda: sunday); at = lambda hour, day=27: datetime(2026, 12, day, hour)
        w.sync = lambda: None; asked = lambda: len(calls("/v1/messages")); before = asked()
        lift = lambda d, title="Lift A", **k: {"date": d, "sport": "Strength", "title": title, "minutes": 60, **k}
        with w.store.tx(): w.store.put("garmin", {"id": "old", "date": "2026-12-01"})
        w.plan_ahead(at(20)); assert asked() == before, "not training, no plan"
        w = magni.App(store_.Store(":memory:"), today=lambda: sunday); w.sync = lambda: None
        with w.store.tx():
            for w_ in demo.app(sunday).demo.workouts(): w.store.put("magni", w_)
            for p in (lift("2026-12-27", "Today", by="Mimir"), lift("2026-12-28", "Old", by="Mimir"), lift("2026-12-30", "Mine"), lift("2027-01-05", "Later", by="Mimir")): w.store.put("planned", {"id": p["title"], **p})
        w.plan_ahead(at(17)); w.plan_ahead(at(20, 26)); assert asked() == before, "only on Sunday evening"
        says({"reply": "", "session": None}, "refusal"); w.plan_ahead(at(18)); assert asked() == before + 1 and not w.chat
        week = [lift(d, exercises=plan["exercises"], why="") for d in ("2026-12-27", "2026-12-29", "2026-12-30", "2027-01-05")]
        says({"reply": "Ready.", "session": plan, "week": week, "moves": [{"date": "2026-12-30", "title": "Mine", "to": None}]}); w.plan_ahead(at(19)); w.plan_ahead(at(20)); assert asked() == before + 2, "tries again after a failure, then once is enough"
        assert calls("/v1/messages")[-1]["model"] == mimir.PLANNER, "the Sunday plan uses the better planner"
        assert [(p["date"], p["title"], "session" in p) for p in w.store.since("planned", "0")] == [("2026-12-27", "Today", False), ("2026-12-29", "Lift A", True), ("2026-12-30", "Mine", False), ("2027-01-05", "Later", False)], "only next week changes, and never what you added"
        w.store.set("planned_ahead", {}); w.chat = []; says({"reply": "", "session": None}, "refusal")
        for _ in range(5): w.plan_ahead(at(21))
        assert asked() == before + 5 and "couldn't plan" in w.chat[-1]["text"], "gives up after three tries and says so"

    # runs on the watch
    with tempfile.TemporaryDirectory() as d:
        w = magni.App(store_.Store(str(Path(d) / "w.db")), today=lambda: TODAY); w.api = lambda: garmin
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
        assert training.build(w.store, TODAY)["planned"][-1]["minutes"] == 25 and shown() == (1, True, 0), "length comes from the steps, and past runs aren't sent"
        w.send_runs(); assert fake.log == [("upload", "Easy", 1500), ("schedule", 1, "2026-12-24"), ("push", 1, 165)] and shown() == (1, False, 0)
        fake.log.clear(); w.send_runs(); assert not fake.log, "pressing again sends nothing"
        w.planned({"remove": w.store.since("planned", TODAY)[0]["id"]}); add("2026-12-26", minutes=30); assert shown() == (1, True, 0)
        w.send_runs(); assert [x[0] for x in fake.log] == ["delete", "upload", "schedule", "push"] and fake.log[0] == ("delete", 1) and fake.log[1][2] == 1800, "a changed plan replaces the old run"
        add("2026-12-27", steps=steps); fake.broken = "schedule"; refused(w.send_runs); half = w.store.get("watch")[-1]["workout"]
        fake.broken = None; fake.log.clear(); w.send_runs(); assert fake.log[0] == ("delete", half) and shown() == (2, False, 0), "a half-sent run is redone, not doubled"
        add("2026-12-28", steps=steps); fake.broken = "upload"; assert "2026-12-28" in refused(w.send_runs) and shown() == (3, True, 1)
        fake.broken = None; w.send_runs(); assert shown() == (3, False, 0)
        moved = w.store.since("planned", "2026-12-28")[0]; w.planned({"move": moved["id"], "date": "2026-12-29"}); assert shown() == (3, True, 0), "a moved run is sent again"
        w.planned({"move": moved["id"], "date": "2026-12-28"}); assert shown() == (3, False, 0)
        w.today = lambda: TODAY + timedelta(4); assert shown() == (2, False, 0), "a run that has passed needs no new press"
        magni.watch = real; magni.WATCH_LOGIN = garmin_.WATCH_LOGIN = Path(d) / "none"; assert "Log in" in refused(w.send_runs) and not w.state()["has"]["watch"]
        for bad in ({**steps, "times": 99}, {**steps, "run": 0}, {"run": 5}, "x"): refused(w.planned, {"date": "2026-12-26", "sport": "Run", "title": "x", "steps": bad})
    x = garmin_.garmin_workout("x", steps)["workoutSegments"][0]["workoutSteps"]
    assert [s["stepOrder"] for s in (x[0], x[1], *x[1]["workoutSteps"], x[2])] == [1, 2, 3, 4, 5] and x[1]["numberOfIterations"] == 5 and x[1]["workoutSteps"][1]["endConditionValue"] == 60
    x = garmin_.garmin_workout("x", {"warm": 0, "run": 30, "walk": 0, "times": 1, "cool": 0})["workoutSegments"][0]["workoutSteps"]
    assert [(s["stepOrder"], s["endConditionValue"]) for s in x] == [(1, 1800)]

    for f, bad in ((a.note, {"text": " "}), (a.planned, {"date": "2026-12-26", "sport": "Chess", "title": "x", "minutes": 30})): refused(f, bad)
    state = training.build(store, TODAY)

    # a planned session can move to another day, and stays the same session
    m = magni.App(store_.Store(":memory:"), today=lambda: TODAY)
    with m.store.tx(): m.store.put("planned", {"id": "x", "date": "2026-12-24", "sport": "Run", "title": "Easy", "minutes": 25, "by": "Mimir", "steps": steps})
    was = m.store.since("planned", "0")[0]; m.planned({"move": "x", "date": "2026-12-30"}); assert m.store.since("planned", "0") == [{**was, "date": "2026-12-30"}]
    for bad in ({"move": "x", "date": "soon"}, {"move": "x"}, {"move": "x", "date": "2029-01-01"}, {"move": "gone", "date": "2026-12-30"}): refused(m.planned, bad)
    assert m.store.since("planned", "0")[0]["date"] == "2026-12-30"

    # history imported from Hevy keeps counting
    def old(day, *exercises):
        start = datetime.fromisoformat(f"2026-12-{day:02}T17:30").timestamp()
        return {"id": f"file:{day}", "date": f"2026-12-{day:02}", "at": "17:30", "type": "lift", "sport": "Strength", "name": 'Push, "heavy"', "start": start, "end": start + 3600, "secs": 3600,
                "exercises": [{"tid": name, "title": name, "sets": sets} for name, *sets in exercises]}
    push18 = old(18, ("Bench Press (Barbell)", ["warmup", 40, 8, None], ["normal", 82.5, 5, None]), ("Pull Up (Assisted)", ["normal", 20, 8, None]), ("Plank", ["normal", None, None, 60]))
    curl, squat = old(7, ("Leg Curl (Machine)", ["normal", 50, 10, None])), old(10, ("Squat (Barbell)", ["normal", 100, 5, None]))
    names = {n: muscles_.guess(n) for n in ("Bench Press (Barbell)", "Pull Up (Assisted)", "Plank", "Leg Curl (Machine)", "Squat (Barbell)")}
    b = magni.App(store_.Store(":memory:"), today=lambda: TODAY); b.api = lambda: garmin; b.sync(); before = len(training.build(b.store, TODAY)["sessions"])
    imported(b.store, push18, curl); b.store.set("templates", names); b.sync()
    f = training.build(b.store, TODAY)
    push = next(x for x in f["sessions"] if x["date"] == "2026-12-18")
    assert len(f["sessions"]) == before and push["name"] == 'Push, "heavy"' and push["source"] == "Hevy and Garmin", "a sync keeps it, and beside the watch it adds no copies"
    assert f["maxes"] == {"Bench Press (Barbell)": 96.2, "Leg Curl (Machine)": 66.7} and dict(f["muscles"]) == {"lats": 1, "chest": 1, "abdominals": 1, "hamstrings": 1, "triceps": .5, "shoulders": .5, "biceps": .5, "upper_back": .5}
    b.store.db.execute("DELETE FROM hevy WHERE id='file:18'"); imported(b.store, squat)
    # nothing recent: show the latest period on record, but keep goals and recovery about today
    late = date(2027, 6, 1); o = training.build(b.store, late); p = o["older"]
    assert not o["sessions"] and not o["lifts"] and o["readiness"]["score"] is None
    assert p["strength"]["until"] == "2026-12-10" and set(p["strength"]["lifts"]) == {"Leg Curl (Machine)", "Squat (Barbell)"} == set(o["maxes"])
    assert p["workouts"]["until"] == p["workouts"]["sessions"][0]["date"] == b.store.newest("garmin", "hevy")
    assert f["older"] == {"strength": None, "workouts": None, "recovery": None} == training.build(store_.Store(":memory:"), late)["older"]
    assert p["recovery"]["until"] == b.store.newest("day") == p["recovery"]["nights"][-1]["date"] and p["recovery"]["readiness"]["score"]
    told = mimir.brief(o); assert "2026-12-10" in str(told["older_training_nothing_since"]) and "'id'" not in str(told)
    town = [{**p["workouts"]["sessions"][0], "name": "Oslo - Run", "source": n} for n in ("Garmin", "Hevy and Garmin")]
    assert [x["name"] for x in mimir.brief_sessions(town)] == [None, "Oslo - Run"], "Garmin names hold places and must not reach Claude"

    # HRV range: one per measured night, from the 12 weeks before it
    hrv = [{"id": str(TODAY - timedelta(40 - i)), "hrv": None if i % 4 == 3 else 90 if i == 40 else 60 + i % 3 * 5} for i in range(41)]
    normal = training.hrv_ranges(hrv[::-1])
    assert len(normal) == 31 - 7 and hrv[3]["id"] not in normal and hrv[8]["id"] not in normal and hrv[9]["id"] in normal, "needs seven nights first"
    assert normal[str(TODAY)] == [60, 70] and training.hrv_ranges(hrv[:40]).items() <= normal.items(), "tonight and later nights don't change it"
    old = [{"id": str(TODAY - timedelta(85 + i)), "hrv": 150} for i in range(9)]
    assert training.hrv_ranges(old + hrv)[str(TODAY)] == normal[str(TODAY)], "nights more than 12 weeks back don't count"
    assert any(x["hrv_range"] for x in s["nights"]) and all(x["hrv"] or not x["hrv_range"] for x in s["nights"])

    # readiness: the night sets it, training drains it, rest brings it back
    nights = {str(TODAY - timedelta(i)): {"sleep": 8, "hrv": 60 + i % 3, "rhr": 50 + i % 2} for i in range(15)}
    hard = {"load": 160, "end": 1e6, "sport": "Hike", "date": str(TODAY), "name": "Oslo - Hike"}; after = lambda h, *s: training.readiness(nights, TODAY, s, 1e6 + h * 3600)
    fresh = after(0); assert fresh["score"] == fresh["morning"] == training.readiness(nights, TODAY)["score"] and fresh["drained_by"] == []
    assert after(0, hard)["score"] == fresh["score"] - 40 and after(12, hard)["score"] == fresh["score"] - 20 and after(0, hard)["morning"] == fresh["score"] and after(96, hard) == fresh
    assert after(0, hard)["level"] == "low" and after(0, hard)["drained_by"] == [{"sport": "Hike", "date": str(TODAY), "points": 40}], "no names: this goes to Claude"
    assert after(0, *[hard] * 9)["score"] == fresh["score"] - 60 and training.readiness({}, TODAY, [hard], 1e6)["score"] is None

    # fatigue: hard sets and time on your legs add to it, and it halves every HALF hours
    hour, day0 = 3600, 1.79e9; main = lambda e: muscles_.shares(e["title"], {"Bench Press (Barbell)": "chest", "Mystery": "other"}[e["title"]])
    gym = lambda n, kind="normal", title="Bench Press (Barbell)", **k: {"id": "g", "name": "Push", "date": "2026-09-21", "type": "lift", "sport": "Strength", "secs": 3600, "load": 90, "end": day0, "exercises": [{"title": title, "sets": [["warmup", 40, 8, None]] + [[kind, 80, 5, None]] * n}], **k}
    tired = lambda sessions, hours=0: training.fatigue(sessions, main, day0 + hours * hour); points = lambda *a: {m: o["points"] for m, o in tired(*a)["muscles"].items()}
    assert points([gym(8)]) == {"chest": 8, "triceps": 4, "shoulders": 4} and points([gym(8)], training.HALF) == {"chest": 4, "triceps": 2, "shoulders": 2}, "warm-ups don't count, helpers get half"
    assert points([gym(8, "failure")])["chest"] == 10 and points([gym(0)]) == {} == points([gym(5, title="Mystery")]) and points([gym(8), gym(8)])["chest"] == 16
    assert training.tired_now(tired([gym(8)])) == {"chest": {"level": "very tired", "hours_until_fresh": 72}, "triceps": {"level": "tired", "hours_until_fresh": 42}, "shoulders": {"level": "tired", "hours_until_fresh": 42}}
    assert training.tired_now(tired([gym(8)], 73)) == {} and tired([gym(8)], 73)["muscles"]["chest"]["last"] == "2026-09-21", "a normal session is gone after three days"
    sore = lambda n, hours: training.fatigue([gym(n)] if n else [], main, day0 + hours * hour, {"chest": day0})
    assert training.tired_now(sore(1, 0))["chest"] == {"level": "tired", "hours_until_fresh": 52, "they_say_its_sore": True} and sore(0, 30)["muscles"]["chest"]["points"] == 2.5, "sore counts as tired, trained or not, and fades"
    assert sore(8, 0)["muscles"]["chest"]["points"] == 8 and "chest" not in sore(0, 53)["muscles"], "it never lowers the estimate, and it ends"
    run = {**gym(0), "type": "run", "sport": "Run", "load": 160, "exercises": []}
    assert points([run])["calves"] == 4.8 and "chest" not in points([run]) and points([{**run, "load": 9000}])["calves"] == 12, "a forgotten watch has a ceiling"
    tour = tired([{**run, "type": "other", "sport": "Ski", "load": 270}]); left = training.tired_now(tour)
    assert max(o["hours_until_fresh"] for o in left.values()) <= 50 and left["lower_back"]["level"] == "slightly tired", "an easy 2.5-hour ski trip is gone in about two days"
    assert all(set(m) <= {n for n, _ in muscles_.MUSCLES} for m in (*training.CARDIO.values(), training.CLIMB)), "only muscles the body can show"
    hike = {**run, "type": "other", "sport": "Hike", "load": 100}; flat, steep = points([{**hike, "up": None}]), points([{**hike, "up": 600}])
    assert flat["quadriceps"] == 2 and steep["quadriceps"] == 5 and steep["glutes"] == 4.75 and points([{**hike, "up": 9999}])["quadriceps"] == 12, "100 m of climbing is half a set for quads and glutes"
    assert points([{**hike, "sport": "Bike", "up": 600}]) == points([{**hike, "sport": "Bike"}]), "on a bike, heart rate already covers it"
    assert tired([gym(0, exercises=[])])["blind"] == "2026-09-21" and not tired([gym(0, exercises=[])], 80)["blind"] and not tired([gym(3), run])["blind"]
    big, small = {**gym(8), "id": "big", "end": day0 - 30 * hour}, {**gym(1), "id": "small"}
    assert [(o["id"], o["points"]) for o in tired([big, small])["muscles"]["chest"]["from"]] == [("big", 4), ("small", 1)], "each workout's part of what's left, biggest first"
    assert "Push" not in str(mimir.brief(f)["muscle_fatigue_now"])
    for name, helpers in (("Seated Leg Curl (Machine)", set()), ("Bicep Curl (Barbell)", {"forearms"}), ("Romanian Deadlift", {"glutes", "lower_back", "traps", "forearms"}), ("Reverse Fly", {"upper_back"}), ("Chest Fly (Machine)", set())):
        assert set(muscles_.shares(name, muscles_.guess(name)["muscle"])) - {muscles_.guess(name)["muscle"]} == helpers, name

    # workouts logged in Magni itself
    m = magni.App(store_.Store(":memory:"), today=lambda: TODAY); m.api = lambda: garmin; m.sync(); imported(m.store, push18, curl); m.store.set("templates", names)
    at = datetime(2026, 12, 18, 17, 32).astimezone().timestamp(); count = len(training.build(m.store, TODAY)["all"])
    bench = lambda *sets: {"title": "Bench Press (Barbell)", "note": "Felt good", "sets": list(sets)}
    logged = lambda **k: {"id": "ab" * 12, "name": "Push", "note": "secret", "start": at, "end": at + 3300, "exercises": [bench(["warmup", 40, 8, None], ["normal", 85, 5, None])], **k}
    m.workout(logged()); m.workout(logged())
    f = training.build(m.store, TODAY); push = next(x for x in f["all"] if x["id"] == "ab" * 12)
    assert len(f["all"]) == count and push["source"] == "Magni and Garmin" and push["vol"] == 425, "a retry adds no copy, and Magni's version replaces Hevy's"
    assert push["hr"] and f["last"]["Bench Press (Barbell)"] == "85 kg × 5" and f["exercises"]["Bench Press (Barbell)"]["last"] == [["warmup", 40, 8, None], ["normal", 85, 5, None]]
    later = lambda i, *sets, **k: logged(id=f"{i:024x}", start=at + i * 86400, end=at + i * 86400 + 60, exercises=[bench(*sets)], **k)
    m.workout(later(2, ["normal", 90, 5, None])); m.workout(later(3, ["normal", 80, 5, None])); m.workout(later(1, ["normal", 92.5, 1, None]))
    prs = lambda: {x["id"][-1]: x["prs"] for x in training.build(m.store, TODAY)["all"] if str(x["id"]).startswith("0" * 20)}
    assert prs() == {"1": [["Bench Press (Barbell)", "Heaviest", 92.5]], "2": [["Bench Press (Barbell)", "Estimated max", 105.0]], "3": []}, "records follow the dates, not the order of arrival"
    m.workout({"remove": f"{1:024x}"}); assert prs()["2"][0][1:] == ["Heaviest", 90]
    m.workout(later(4, ["normal", 60, 5, None], name="Edited")); m.workout(later(4, ["failure", 61, 6, None], name="Edited twice"))
    assert [x["name"] for x in training.build(m.store, TODAY)["log"]][0] == "Edited twice"
    # workouts saved for later count for nothing until they're done
    before = training.build(m.store, TODAY); later_ = {"id": "aa" * 12, "name": "Lift A", "exercises": [{"title": "Pull Up", "sets": [["normal", None, 5, None]] * 3}, {"title": "Sled push", "type": "duration", "muscle": "quadriceps", "sets": [["normal", None, None, None]]}]}
    m.saved(later_); after_ = training.build(m.store, TODAY); assert [w["name"] for w in after_["saved"]] == ["Lift A"] and after_["log"] == before["log"] and after_["muscles"] == before["muscles"] and after_["exercises"]["Sled push"]["muscle"] == "quadriceps"
    m.saved({**later_, "name": "Lift A2"}); m.saved({**later_, "id": "ab" * 12, "name": "Lift B"}); assert [w["name"] for w in m.store.get("saved")] == ["Lift A2", "Lift B"], "saving again replaces it"
    for bad in ({"id": "x"}, {"name": ""}, {"exercises": []}, {"exercises": [{"title": "Pull Up", "sets": [["normal", -5, 5, None]]}]}): refused(m.saved, {**later_, **bad})
    m.saved({"remove": "aa" * 12}); m.saved({"remove": "ab" * 12}); assert m.store.get("saved") == []
    lib = muscles_.LIBRARY; muscles = {x for x, _ in muscles_.MUSCLES}
    assert len({n.lower() for n in lib}) == len(lib) > 80 and all(t["type"] in muscles_.KINDS and {t["muscle"], *t["helps"]} <= muscles and t["muscle"] not in t["helps"] for t in lib.values())
    empty = training.build(store_.Store(":memory:"), TODAY); assert set(empty["exercises"]) == set(lib) and not empty["muscles"] and not any(x["date"] for x in empty["exercises"].values()), "a new Magni has exercises to pick from"
    hang = {"title": "Dead hang", "type": "duration", "muscle": "forearms", "sets": [["normal", None, None, 45]]}
    m.workout(logged(id="cd" * 12, start=at + 3 * 86400 + 9000, end=at + 3 * 86400 + 9600, exercises=[hang])); f = training.build(m.store, TODAY)
    assert f["exercises"]["Dead hang"]["timed"] and dict(f["muscles"])["forearms"] == 1 and "Dead hang" not in f["maxes"]
    m.store.set("templates", {"x1": {"title": "Bench Press (Barbell)", "type": "weight_reps", "muscle": "chest"}}); f = training.build(m.store, TODAY)
    assert f["exercises"]["Dead hang"]["muscle"] == "forearms" and dict(f["muscles"])["chest"], "new Hevy ids don't break exercises already logged"
    # muscles you choose yourself beat the guess, for new and existing exercises
    carry = {"title": "Bag carry", "type": "duration", "muscle": "forearms", "helps": ["traps", "abdominals", "traps", "forearms"], "sets": [["normal", None, None, 45]]}
    m.workout(logged(id="ce" * 12, start=at + 3 * 86400 + 9700, end=at + 3 * 86400 + 9900, exercises=[carry])); g = training.build(m.store, TODAY); count = lambda s, k: dict(s["muscles"]).get(k, 0)
    assert g["exercises"]["Bag carry"]["helps"] == ["traps", "abdominals"] and count(g, "traps") - count(f, "traps") == .5 and count(g, "forearms") - count(f, "forearms") == 1
    assert g["exercises"]["Bench Press (Barbell)"]["helps"] == ["triceps", "shoulders"], "still judged by name"
    m.muscles({"title": "Bench Press (Barbell)", "muscle": "triceps", "helps": []}); h = training.build(m.store, TODAY)
    assert h["exercises"]["Bench Press (Barbell)"]["helps"] == [] and count(h, "chest") < count(g, "chest") and not count(h, "shoulders") and h["maxes"] == g["maxes"], "logged workouts are counted again"
    for bad in ({"title": "Nope"}, {"muscle": "tail"}, {"helps": ["tail"]}, {"helps": "traps"}, {"helps": [[]]}, {"title": []}): refused(m.muscles, {"title": "Bag carry", "muscle": "chest", "helps": [], **bad})
    for bad in ({}, {"muscle": "tail"}, {"muscle": ["chest"]}, {"muscle": "other"}): refused(m.sore, bad)
    m.sore({"muscle": "calves"}); m.sore({"muscle": "chest"}); m.sore({"muscle": "chest", "remove": True}); assert set(m.store.get("sore")) == {"calves"}; m.sore({"muscle": "calves", "remove": True})
    m.workout({"remove": "ce" * 12}); m.muscles({"title": "Bench Press (Barbell)", "muscle": "chest"})
    told = json.dumps(mimir.brief(f)); assert "Edited twice" in told and "secret" not in told and "Felt good" not in told
    kept = len(m.store.since("magni", "0")); one = ["normal", 80, 5, None]
    for bad in ({"id": "../x"}, {"id": None}, {"name": " "}, {"start": at + 9e4}, {"end": at + 9e5}, {"start": float("nan")}, {"start": "x"}, {"end": 9e11, "start": 9e11 - 5}, {"exercises": []}, {"exercises": "x"}, {"exercises": [bench()]},
                {"exercises": [bench(["normal", -1, 5, None])]}, {"exercises": [bench(["normal", float("nan"), 5, None])]}, {"exercises": [bench(["normal", 80, 5.5, None])]}, {"exercises": [bench(["normal", 80, True, None])]},
                {"exercises": [bench(["normal", 80, None, None])]}, {"exercises": [bench(["best", 80, 5, None])]}, {"exercises": [bench(["normal", 80, 5])]}, {"exercises": [{"title": "", "sets": [one]}]},
                {"exercises": [{"title": "New", "type": "magic", "muscle": "chest", "sets": [one]}]}, {"exercises": [{"title": "New", "type": "duration", "muscle": [], "sets": [one]}]}, {"note": 5}, {"note": "x" * 2001}):
        refused(m.workout, logged(**{"id": "ef" * 12, **bad}))
    assert len(m.store.since("magni", "0")) == kept and "New" not in training.build(m.store, TODAY)["exercises"], "a bad workout changes nothing"
    late = training.build(m.store, date(2027, 8, 1)); assert late["older"]["strength"]["until"] == "2026-12-22" and late["log"]

    # the web server refuses other sites
    site, base = serve(magni.handler(demo.app(TODAY)))
    def hit(path, data=None, **headers):
        r = urllib.request.Request(base + path, data and json.dumps(data).encode(), {k.replace("_", "-"): v for k, v in headers.items()})
        try: return urllib.request.urlopen(r).status
        except urllib.error.HTTPError as e: return e.code
    js = {"Content_Type": "application/json"}
    assert hit("/api/state") == 200 and hit("/api/import", {"csv": "x"}, **js) == 400 == hit("/api/save", {"id": "x"}, **js) and hit("/api/state", Host="evil.example") == 403 and hit("/settings.env") == 404 and hit("/api/track/1") == 400 and hit("/api/track/1", Host="evil.example") == 403 and hit("/api/track/x") == 404 and hit("/api/map/norway/99/1/1") == 404 and hit("/api/map/norway/3/1/1", Host="evil.example") == 403 and hit("/../settings.env") == 404
    assert hit("/api/sync", {"a": 1}, **js) == 200 and hit("/api/sync", {"a": 1}, Origin="https://evil.example", **js) == 403
    port = base.rsplit(":", 1)[1]
    assert hit("/api/sync", {"a": 1}, Origin=base, **js) == 200 and hit("/api/sync", {"a": 1}, Origin="http://127.0.0.1:1", **js) == 403, "not another program on the same machine"
    assert hit("/api/state", Host="100.64.0.9:4747") == 403 and hit("/api/state", Host="localhost.evil.example:" + port) == 403
    magni.NAMES.add("100.64.0.9")
    assert hit("/api/state", Host="100.64.0.9:4747") == 200 and hit("/api/sync", {"a": 1}, Host="100.64.0.9:4747", Origin="http://100.64.0.9:4747", **js) == 200
    big = {"id": "ab" * 12, "name": "Big", "start": 1.79e9, "end": 1.79e9 + 3600, "exercises": [{"title": "Plank", "note": "x" * 300, "sets": [["normal", None, None, 60]] * 40}] * 30}
    assert hit("/api/workout", big, **js) == 200 and hit("/api/workout", {**big, "exercises": []}, **js) == 400 and hit("/api/workout", big, Origin="https://evil.example", **js) == 403
    with urllib.request.urlopen(base + "/apple-touch-icon.png?v=1") as r: assert r.headers["Content-Type"] == "image/png" and r.read(4) == b"\x89PNG"
    with urllib.request.urlopen(base + "/sw.js") as r: assert "javascript" in r.headers["Content-Type"] and "worker-src 'self'" in r.headers["Content-Security-Policy"]
    page = (Path(magni.HERE) / "web" / "index.html").read_text()
    names = [n for which in ("DAY", "EVENING") for n in re.search(rf"const {which} = \[('.*?)\]", page)[1].strip("'").split("', '")]
    assert len(names) == len(set(names)) == 11 and {f"/photos/{n}{size}.webp" for n in names for size in ("", "-phone")} == {p for p in magni.FILES if p.startswith("/photos/")}
    with urllib.request.urlopen(base + f"/photos/{names[0]}.webp") as r: assert r.headers["Content-Type"] == "image/webp" and r.read(4) == b"RIFF"
    clips = set(muscles_.CLIPS.values())
    assert set(muscles_.CLIPS) <= set(lib) and {f"/moves/{c}{still}.webp" for c in clips for still in ("", "-still")} == {p for p in magni.FILES if p.startswith("/moves/")}, "every exercise's animation exists, and none is left over"
    assert empty["exercises"]["Plank"]["clip"] == "plank" and empty["exercises"]["Wall Sit"]["clip"] is None and hit("/moves/plank.webp") == hit("/moves/plank-still.webp") == 200
    assert hit("/api/sync", {"a": 1}, Content_Type="text/plain") == 400 and hit("/api/goal", [1], **js) == 400

    # the settings file is private
    with tempfile.TemporaryDirectory() as d:
        store_.SETTINGS = Path(d) / "settings.env"
        assert store_.settings()["GARMIN_KEY"] == "" and store_.SETTINGS.stat().st_mode & 0o777 == 0o600
    print("all checks passed")


main()
