"""Magni's storage: the private settings file and the SQLite database."""
import json, os, sqlite3, threading
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent  # the project folder
DATA = Path(os.environ.get("MAGNI_DATA") or HERE / "data")
WATCH_LOGIN = DATA / "garmin-login" / "garmin_tokens.json"  # unlike GARMIN_KEY this can change the account. The password is never saved
SETTINGS = (DATA if os.environ.get("MAGNI_DATA") else HERE) / "settings.env"  # in Docker everything private is in one folder
TEMPLATE = """# Magni's private settings. Paste each key after the = sign, then save.
# Never share this file.

# https://connect.garmin.com/app/settings/personalApiToken
GARMIN_KEY=

# https://platform.claude.com/settings/keys
ANTHROPIC_API_KEY=
"""


class Problem(Exception):
    """An error whose text is safe and useful to show on the page."""


def settings():
    """Read fresh every time, so a pasted key works without a restart."""
    if not SETTINGS.exists():
        fd = os.open(SETTINGS, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(TEMPLATE)
    pairs = (l.split("=", 1) for l in SETTINGS.read_text().splitlines() if "=" in l and not l.lstrip().startswith("#"))
    return {k.strip(): v.strip().strip("\"'") for k, v in pairs}


# ---------- storage ----------
class Store:
    def __init__(self, path):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        if path != ":memory:":
            os.chmod(path, 0o600)
        with self.tx():
            # "hevy" is history from before Magni logged workouts itself. Nothing adds to it any more, but it still counts
            for table in ("garmin", "hevy", "magni", "day", "track", "planned"):
                self.db.execute(f"CREATE TABLE IF NOT EXISTS {table} (id TEXT PRIMARY KEY, date TEXT, json TEXT)")
            self.db.execute("CREATE TABLE IF NOT EXISTS kv (id TEXT PRIMARY KEY, json TEXT)")

    @contextmanager
    def tx(self):
        with self.lock, self.db:
            yield self.db

    def get(self, key, default=None):
        with self.lock:
            row = self.db.execute("SELECT json FROM kv WHERE id=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set(self, key, value):
        with self.tx() as db:
            db.execute("REPLACE INTO kv VALUES (?,?)", (key, json.dumps(value)))

    def put(self, table, item):
        self.db.execute(f"REPLACE INTO {table} VALUES (?,?,?)", (str(item["id"]), item["date"], json.dumps(item)))

    def newest(self, *tables):
        with self.lock:
            return max((self.db.execute(f"SELECT max(date) FROM {t}").fetchone()[0] or "" for t in tables)) or None

    def since(self, table, day):
        with self.lock:
            return [json.loads(r[0]) for r in self.db.execute(f"SELECT json FROM {table} WHERE date>=? ORDER BY date", (str(day),))]
