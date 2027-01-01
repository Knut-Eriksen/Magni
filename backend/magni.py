"""Magni: a private training dashboard. Runs on this Mac, or on a Pi behind Tailscale. See README.md."""
import json, os, re, secrets, sys, threading, time, webbrowser, zipfile
import urllib.parse
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from garmin import Garmin, HttpFail, as_sent, explain, garmin_workout, http, read_fit, sync_garmin, track, watch, watch_login, watch_problem
from mimir import MODEL, PLANNER, ask_claude, check_session
from muscles import MUSCLES, check_workout, chosen, exercises
from places import OUTINGS, place
from store import DATA, HERE, Problem, Store, WATCH_LOGIN, settings
from training import build, check_planned, new_goal

PORT = 4747
# Magni has no login: these are the only names it answers to. On the Pi, compose.yaml adds the Tailscale address.
NAMES = {"127.0.0.1", "localhost", *filter(None, os.environ.get("MAGNI_NAMES", "").lower().split(","))}


class NoRecording(Problem):
    """There is none, so asking again won't help."""


# ---------- the app ----------
class App:
    def __init__(self, store, demo=None, today=date.today):
        self.store, self.demo, self.today = store, demo, today
        self.busy, self.asking, self.sending = threading.Lock(), threading.Lock(), threading.Lock()
        self.chat, self.errors, self.garmin = [], {}, None  # ponytail: chat is forgotten on restart; save it if that gets annoying

    def api(self):
        if self.demo:
            return self.demo
        g = settings().get("GARMIN_KEY")
        if g and (not self.garmin or self.garmin.key != g):
            self.garmin = Garmin(g)  # kept between syncs so its 24-hour token is reused
        return self.garmin if g else None

    def state(self):
        return {**build(self.store, self.today()), "demo": bool(self.demo), "has": {"garmin": bool(self.api()),
                "claude": not self.demo and bool(settings().get("ANTHROPIC_API_KEY")), "watch": not self.demo and WATCH_LOGIN.exists()},
                "watch": self.runs()[2],
                "errors": self.errors, "synced": self.store.get("synced"), "chat": self.chat,
                "latest": {"garmin": self.store.newest("garmin", "day"), "lift": self.store.newest("hevy", "magni")}}

    def sync(self):
        with self.busy:
            garmin = self.api()
            if not garmin:
                return
            try:
                sync_garmin(self.store, garmin, self.today())
            except Exception as e:  # what's already saved must still show
                print(f"Garmin sync failed: {type(e).__name__} {e if isinstance(e, HttpFail) else ''}", file=sys.stderr)
                self.errors = {"Garmin": explain("Garmin", e)}
            else:
                self.errors = {}
                self.store.set("synced", time.time())
                if not self.demo:
                    self.find_places()

    def find_places(self, most=3):
        """Looks up where the newest unnamed trips went. A few per sync, so nobody waits long, and older ones follow later."""
        places = self.store.get("places", {})
        trips = [g for g in reversed(self.store.since("garmin", "0")) if g["sport"] in OUTINGS and str(g["id"]) not in places]
        for g in trips[:most]:
            try:
                track = self.track(str(g["id"]))
                if "route" not in track:  # an old copy, because Garmin didn't answer
                    return
                name = place(track)
            except NoRecording:
                name = ""
            except Exception as e:  # a nice-to-have: Garmin's name stays, and the next sync tries again
                return print(f"Finding a place name failed: {type(e).__name__}", file=sys.stderr)
            places[str(g["id"])] = name
            self.store.set("places", places)

    @contextmanager
    def mimir(self):
        if self.demo:
            raise Problem("Mimir can't answer in the demo. Add your keys first.")
        key = settings().get("ANTHROPIC_API_KEY")
        if not key:
            raise Problem("Add your Claude key to settings.env to use Mimir.")
        if not self.asking.acquire(blocking=False):
            raise Problem("Mimir is still working on the last thing you asked.")
        try:
            yield key
        finally:
            self.asking.release()

    def ask(self, question, only=None):
        """`only` is the first and last day a plan may touch. It's for plans they didn't ask for, so those never change what they added either."""
        if not isinstance(question, str) or not 0 < len(question.strip()) <= 2000:
            raise Problem("Write a question of up to 2,000 characters.")
        with self.mimir() as key:
            question, state = question.strip(), build(self.store, self.today())
            known = set(exercises(self.store))
            titles = sorted(t for t in state["last"] if t in known) or sorted(known)
            reply, session, week, moves = ask_claude(key, state, titles, self.chat[-12:], question, self.track, PLANNER if only else MODEL)
            if only:
                own = {(p["date"], p["sport"]) for p in state["planned"] if p.get("by") != "Mimir"}
                moves, session, week = [], None, [p for p in week or [] if only[0] <= p["date"] <= only[1] and (p["date"], p["sport"]) not in own]
                if not week:
                    raise Problem("Mimir didn't come up with a plan. Try asking again.")
            if week:
                if len(week) > 60 or not all(state["today"] <= p["date"] <= str(self.today() + timedelta(28)) for p in week):
                    raise Problem("Mimir's plan had days that didn't make sense, so I threw it away. Try asking again.")
                week = [{**check_planned(p, self.today()), "by": "Mimir", **({"session": check_session({k: p.get(k) or "" for k in ("title", "minutes", "why", "exercises")}, titles, state)}
                         if p["sport"] == "Strength" and p.get("exercises") else {})} for p in week]
            if session:
                session = check_session(session, titles, state)
            with self.store.tx() as db:
                for m in moves:  # first, so a new version in the week or session lands on the moved one
                    self.move_session(m, state["today"])
                if week:
                    written = {(p["date"], p["title"].lower()): p["session"] for p in self.store.since("planned", state["today"]) if p.get("session")}
                    db.execute("DELETE FROM planned WHERE date BETWEEN ? AND ? AND json_extract(json,'$.by')='Mimir'", only or (state["today"], "9999"))
                    for p in week if not only else ():  # the same sport on the same day is a new version, even of one they added
                        db.execute("DELETE FROM planned WHERE date=? AND json_extract(json,'$.sport')=? AND json_extract(json,'$.by') IS NULL", (p["date"], p["sport"]))
                    for p in week:  # a gym day that comes back without exercises keeps the ones it had
                        s = p["sport"] == "Strength" and not p.get("session") and written.get((p["date"], p["title"].lower()))
                        self.store.put("planned", {**p, "minutes": s["minutes"], "session": s} if s else p)
                if session:
                    self.write_session(session, state["today"])
            self.chat += [{"who": "user", "text": question}, {"who": "assistant", "text": reply, "planned": bool(session), "week": bool(week or moves)}]

    def plan_ahead(self, now):
        """Plans next week on Sunday evening, without being asked. Called every half hour, and gives up after three tries."""
        if now.weekday() != 6 or now.hour < 18 or self.demo or not settings().get("ANTHROPIC_API_KEY"):
            return
        first, last = str(now.date() + timedelta(1)), str(now.date() + timedelta(7))
        before = self.store.get("planned_ahead", {})
        tries = before.get("tries", 0) + 1 if before.get("week") == first else 1
        if tries > 3:
            return
        self.store.set("planned_ahead", {"week": first, "tries": tries})  # first, so a crash can't make it ask forever
        self.sync()
        if self.errors and tries < 3:
            return  # better with this week's training in it
        if (self.store.newest("garmin", "hevy", "magni") or "") >= str(now.date() - timedelta(14)):  # not training: don't spend credit
            question = f"It's Sunday evening. Plan my next week, from Monday {first} to Sunday {last}, with the exercises for every gym day. Keep what's already planned there and fill in the rest."
            try:
                self.ask(question, (first, last))
            except Problem as e:
                print("Planning the week failed", file=sys.stderr)
                if tries == 3:
                    self.chat += [{"who": "user", "text": question}, {"who": "assistant", "text": f"I couldn't plan your week. {e}"}]
                return
        self.store.set("planned_ahead", {"week": first, "tries": 3})

    def move_session(self, m, today):
        """Moves or removes one planned session because they asked Mimir to. Call it inside a transaction."""
        item = next((p for p in self.store.since("planned", today) if (p["date"], p["title"].lower()) == (m["date"], m["title"].strip().lower())), None)
        if not item:
            raise Problem("Mimir couldn't find that session in your calendar, so nothing was changed. Try asking again.")
        if m["to"] is None:
            return self.store.db.execute("DELETE FROM planned WHERE id=?", (item["id"],))
        to = check_planned({**item, "date": m["to"]}, self.today())["date"]
        if to < today:
            raise Problem("Mimir tried to move a session to a day that has passed, so nothing was changed. Try asking again.")
        self.store.put("planned", {**item, "date": to})

    def write_session(self, session, day):
        """Puts the exercises in that day's gym entry in the calendar, or adds one. Call it inside a transaction."""
        gym = [p for p in self.store.since("planned", day) if p["date"] == day and p["sport"] == "Strength"]
        entry = next((p for p in gym if p.get("session")), gym[0] if gym else {"id": secrets.token_hex(6), "date": day, "sport": "Strength", "by": "Mimir"})
        self.store.put("planned", {**entry, "title": session["title"], "minutes": session["minutes"], "session": session})

    def drop(self, table, item):
        with self.store.tx() as db:
            db.execute(f"DELETE FROM {table} WHERE id=?", (str(item),))

    def planned(self, d):
        if d.get("remove"):
            return self.drop("planned", d["remove"])
        if d.get("move"):
            with self.store.tx():
                item = next((p for p in self.store.since("planned", "0") if p["id"] == d["move"]), None)
                if not item:
                    raise Problem("That session isn't on the plan any more.")
                return self.store.put("planned", {**item, "date": check_planned({**item, "date": d.get("date")}, self.today())["date"]})
        item = check_planned(d, self.today())
        with self.store.tx():
            self.store.put("planned", item)

    def runs(self):
        """Which runs Garmin still needs, which of Magni's it should lose, and a summary for the page."""
        today, sent = str(self.today()), self.store.get("watch", [])
        want = [as_sent(p) for p in self.store.since("planned", today) if p["sport"] == "Run" and p["date"] <= str(self.today() + timedelta(28))]
        there = [s["run"] for s in sent if s.get("done")]
        new, old = [r for r in want if r not in there], [s for s in sent if not s.get("done") or s["run"] not in want]
        unsure = [s["run"][0] for s in sent if "workout" not in s]
        return new, old, {"runs": len(want), "changed": bool(new or [s for s in old if s["run"][0] >= today]), "unsure": unsure}

    def send_runs(self):
        """Makes Garmin match the plan. Every step is written down first, so pressing again after a failure picks up where it stopped."""
        if self.demo:
            raise Problem("This is only the demo, so there's nothing to send.")
        if not self.sending.acquire(blocking=False):
            raise Problem("Magni is already sending your runs.")
        entry = None
        try:
            garmin = watch()
            new, old, _ = self.runs()
            sent = self.store.get("watch", [])
            for s in old:  # only workouts Magni made itself
                for remove, item in ((garmin.unschedule_workout, s.get("scheduled")), (garmin.delete_workout, s.get("workout"))):
                    try:
                        if item:
                            remove(item)
                    except Exception as e:
                        if "NotFound" not in type(e).__name__:  # already removed in Garmin is fine
                            raise
                sent.remove(s)
                self.store.set("watch", sent)
            device = garmin.get_device_last_used()["userDeviceId"] if new else None
            for run in new:
                entry = {"run": run}
                sent.append(entry)
                self.store.set("watch", sent)
                entry["workout"] = garmin.upload_workout(garmin_workout(*run[1:]))["workoutId"]
                self.store.set("watch", sent)
                entry["scheduled"] = garmin.schedule_workout(entry["workout"], run[0])["workoutScheduleId"]
                self.store.set("watch", sent)
                garmin.push_workout_to_device(entry["workout"], device)
                entry["done"] = True
                self.store.set("watch", sent)
        except Problem:
            raise
        except Exception as e:
            print(f"Sending runs failed: {type(e).__name__}", file=sys.stderr)
            if entry and "workout" not in entry:  # it may exist in Garmin without Magni knowing its number
                raise Problem(f"Garmin never confirmed the run on {entry['run'][0]}. Check your workouts in Garmin Connect before sending again, or you may get two.") from None
            raise Problem(watch_problem(e)) from None
        finally:
            self.sending.release()

    def note(self, d):
        with self.store.lock:
            notes = self.store.get("notes", [])
            if d.get("remove"):
                notes = [n for n in notes if n["id"] != d["remove"]]
            else:
                text = d.get("text")
                if not isinstance(text, str) or not 0 < len(text.strip()) <= 300:
                    raise Problem("Write a note of up to 300 characters.")
                if len(notes) >= 40:
                    raise Problem("Forty notes is the most Mimir keeps. Remove one first.")
                notes.append({"id": secrets.token_hex(4), "text": text.strip()})
            self.store.set("notes", notes)

    def track(self, gid):
        """Heart rate, pace, height, hills and route of one workout. Fetched once, then kept."""
        with self.store.lock:
            row = self.store.db.execute("SELECT json FROM track WHERE id=?", (gid,)).fetchone()
            known = self.store.db.execute("SELECT date FROM garmin WHERE id=?", (gid,)).fetchone()
        old = row and json.loads(row[0])
        if old and {"route", "hills"} <= old.keys():
            return old
        try:
            return self.fetch_track(gid, known)
        except Problem:
            if old:  # saved before Magni had maps or hills; better without one than not at all
                return old
            raise

    def fetch_track(self, gid, known):
        garmin = self.api()
        if not known or not garmin:
            raise Problem("Garmin has no recording of this one.")
        try:
            got = {**track(read_fit(garmin.file(f"/download-service/files/activity/{gid}"))), "id": gid, "date": known[0]}
        except HttpFail as e:
            raise NoRecording("Garmin has no recording of this one.") if e.status == 404 else Problem(explain("Garmin", e)) from None
        except OSError as e:
            raise Problem(explain("Garmin", e)) from None
        except (AssertionError, IndexError, KeyError, StopIteration, zipfile.BadZipFile):
            raise NoRecording("Magni couldn't read this recording.") from None
        with self.store.tx():
            self.store.put("track", got)
        return got

    def workout(self, d):
        """Saving again replaces the same workout, so the phone can retry until it gets an answer."""
        if d.get("remove"):
            return self.drop("magni", d["remove"])
        item, new = check_workout(d, exercises(self.store), time.time())
        with self.store.tx():
            self.store.put("magni", item)
            if new:
                self.store.set("exercises", {**self.store.get("exercises", {}), **new})

    def saved(self, d):
        """Workouts made ready for later. They count for nothing until they're started and finished."""
        with self.store.tx():
            saved = self.store.get("saved", [])
            if d.get("remove"):
                return self.store.set("saved", [w for w in saved if w["id"] != d["remove"]])
            now = time.time()
            item, new = check_workout({**d, "start": now, "end": now}, exercises(self.store), now, blank=True)
            item = {"at": now, **{k: item[k] for k in ("id", "name", "note", "exercises")}}
            known = any(w["id"] == item["id"] for w in saved)
            if not known and len(saved) >= 40:
                raise Problem("Forty saved workouts is the most Magni keeps. Delete one first.")
            self.store.set("saved", [item if w["id"] == item["id"] else w for w in saved] + ([] if known else [item]))
            if new:
                self.store.set("exercises", {**self.store.get("exercises", {}), **new})

    def muscles(self, d):
        """Change which muscles an exercise trains. Workouts already logged are counted the new way too."""
        with self.store.lock:
            known = exercises(self.store)
            try:
                move = {**known[d["title"]], **chosen(d)}
            except (AssertionError, KeyError, TypeError):
                raise Problem("Magni couldn't change that exercise.") from None
            self.store.set("exercises", {**self.store.get("exercises", {}), d["title"]: move})

    def sore(self, d):
        """You know better than the estimate when a muscle is sore. Saying it again starts the clock again."""
        if d.get("muscle") not in [m for m, _ in MUSCLES]:
            raise Problem("Magni doesn't know that muscle.")
        with self.store.lock:
            sore = self.store.get("sore", {})
            sore.pop(d["muscle"], None)
            self.store.set("sore", sore if d.get("remove") else {**sore, d["muscle"]: time.time()})

    def goal(self, d):
        with self.store.lock:
            goals = self.store.get("goals", [])
            if d.get("remove"):
                goals = [g for g in goals if g["id"] != d["remove"]]
            else:
                if len(goals) >= 12:
                    raise Problem("Twelve goals is the most Magni can show.")
                goals.append(new_goal(d, self.today()))
            self.store.set("goals", goals)
            for shown, g in zip(build(self.store, self.today())["goals"], goals):
                if g["kind"] != "weekly" and "from" not in g and shown["from"]:
                    g["from"] = shown["from"]  # remember the starting point, so progress doesn't shift with the 12-week window
            self.store.set("goals", goals)


# Fetched here and kept, so the browser never talks to the map services and each square is asked for once.
# ponytail: kept forever; delete data/map to get newer maps
MAPS = {"norway": "https://cache.kartverket.no/v1/wmts/1.0.0/topograatone/default/webmercator/{z}/{y}/{x}.png", "world": "https://tile.openstreetmap.org/{z}/{x}/{y}.png"}


def map_square(layer, z, x, y):
    if not (3 <= z <= 18 and x < 2 ** z and y < 2 ** z):
        raise Problem("No such map square.")
    path = DATA / "map" / layer / f"{z}-{x}-{y}.png"
    if path.exists():
        return path.read_bytes()
    raw = http("GET", MAPS[layer].format(z=z, x=x, y=y), {"Accept": "image/png", "User-Agent": "personal-training-dashboard/1.0"})
    if raw[:4] != b"\x89PNG" or len(raw) < 1000 and layer == "norway":  # Kartverket sends a tiny blank square outside Norway
        raise Problem("Nothing on the map here.")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    part = path.with_suffix("." + secrets.token_hex(4))
    part.write_bytes(raw)
    part.replace(path)
    return raw


FILES = {"/": ("index.html", "text/html; charset=utf-8"), "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
         "/apple-touch-icon.png": ("apple-touch-icon.png", "image/png"),
         **{f"/photos/{p.name}": (f"photos/{p.name}", "image/webp") for p in (HERE / "web" / "photos").glob("*.webp")},
         **{f"/moves/{p.name}": (f"moves/{p.name}", "image/webp") for p in (HERE / "web" / "moves").glob("*.webp")}}


def handler(app):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def reply(self, status, body, kind="application/json"):
            self.send_response(status)
            for k, v in {"Content-Type": kind, "Content-Length": len(body), "Cache-Control": "max-age=86400" if kind.startswith("image/") else "no-store",
                         "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                         "Content-Security-Policy": "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; worker-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"}.items():
                self.send_header(k, str(v))
            self.end_headers()
            self.wfile.write(body)

        def local(self):
            """Other websites open in the browser must not be able to read or change anything here."""
            host, origin = (self.headers.get("Host") or "").lower(), self.headers.get("Origin")
            if host.rsplit(":", 1)[0] in NAMES and origin in (None, f"http://{host}", f"https://{host}"):
                return True
            self.reply(403, b'{"error":"Not allowed"}')

        def do_GET(self):
            if not self.local():
                return
            path = urllib.parse.urlsplit(self.path).path
            if path == "/api/state":
                self.reply(200, json.dumps(app.state()).encode())
            elif path.startswith("/api/track/") and path[11:].isdigit():
                try:
                    self.reply(200, json.dumps(app.track(path[11:])).encode())
                except Problem as e:
                    self.reply(400, json.dumps({"error": str(e)}).encode())
            elif square := re.fullmatch(r"/api/map/(norway|world)/([0-9]{1,2})/([0-9]{1,6})/([0-9]{1,6})", path):
                try:
                    self.reply(200, map_square(square[1], *map(int, square.groups()[1:])), "image/png")
                except (Problem, HttpFail, OSError):
                    self.reply(404, b'{"error":"No map here"}')
            elif path in FILES:
                self.reply(200, (HERE / "web" / FILES[path][0]).read_bytes(), FILES[path][1])
            else:
                self.reply(404, b'{"error":"Not found"}')

        def do_POST(self):
            if not self.local():
                return
            jobs = {"/api/sync": lambda d: app.sync(), "/api/ask": lambda d: app.ask(d.get("question")),
                    "/api/goal": app.goal,
                    "/api/planned": app.planned, "/api/watch": lambda d: app.send_runs(), "/api/note": app.note, "/api/workout": app.workout, "/api/muscles": app.muscles, "/api/sore": app.sore, "/api/saved": app.saved}
            try:
                size = int(self.headers.get("Content-Length") or 0)
                if self.headers.get("Content-Type") != "application/json" or not 0 < size <= {"/api/workout": 1_000_000, "/api/saved": 1_000_000}.get(self.path, 20_000) or self.path not in jobs:
                    return self.reply(400, b'{"error":"Bad request"}')
                data = json.loads(self.rfile.read(size))
                if not isinstance(data, dict):
                    raise ValueError
                jobs[self.path](data)
                self.reply(200, json.dumps(app.state()).encode())
            except Problem as e:
                self.reply(400, json.dumps({"error": str(e), "state": app.state()}).encode())
            except ValueError:
                self.reply(400, b'{"error":"Bad request"}')
            except Exception as e:
                print(f"{self.path} failed: {type(e).__name__}", file=sys.stderr)
                self.reply(500, b'{"error":"Something went wrong in Magni."}')
    return Handler


class Server(ThreadingHTTPServer):
    request_queue_size = 128  # the usual 5 drops connections when a map asks for all its squares at once


def make_app(force_demo=False):
    path = DATA / "magni.db"
    if force_demo or not (settings().get("GARMIN_KEY") or path.exists()):
        import demo
        return demo.app()
    path.parent.mkdir(mode=0o700, exist_ok=True)
    return App(Store(str(path)))


class Switch:
    """Leaves the demo by itself once the Garmin key is saved."""
    def __init__(self, force_demo):
        self.force, self.app, self.lock = force_demo, make_app(force_demo), threading.Lock()

    def __getattr__(self, name):
        with self.lock:
            if self.app.demo and not self.force and settings().get("GARMIN_KEY"):
                self.app = make_app()
            return getattr(self.app, name)


def every_half_hour(app):
    while True:
        try:
            app.plan_ahead(datetime.now())
        except Exception as e:
            print(f"Planning the week failed: {type(e).__name__}", file=sys.stderr)
        time.sleep(1800)


def main():
    if "--garmin-login" in sys.argv:
        return watch_login()
    url = f"http://127.0.0.1:{PORT}"
    app = Switch("--demo" in sys.argv)
    try:
        server = Server((os.environ.get("MAGNI_LISTEN", "127.0.0.1"), PORT), handler(app))
    except OSError:
        print(f"Magni is already running at {url}")
        return "--no-open" in sys.argv or webbrowser.open(url)
    print(f"Magni is running at {url}\nKeep this window open. Press Control-C to stop.")
    if "--no-open" not in sys.argv:
        webbrowser.open(url)
    if os.environ.get("MAGNI_PLAN_AHEAD"):  # only on the Pi, or the Mac would pay for a second plan
        threading.Thread(target=every_half_hour, args=(app,), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    import magni  # demo.py imports this file too; both must share one copy, or errors raised in one aren't recognised in the other
    magni.main()
