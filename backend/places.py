"""Better names than Garmin's: "Fiskarmo fjellski" and "3 km easy". Places come from Kartverket."""
import json, math, urllib.parse

from garmin import http

OUTINGS = {"Ski": "fjellski", "Hike": "hike", "Walk": "walk"}
SUMMITS = {"Fjell", "Topp"}
GOALS = SUMMITS | {"Seter/støl", "Setervoll", "Turisthytte", "Gard", "Navnegard", "Bruk", "Grend", "Bygdelag (bygd)", "Tettsted", "Tettbebyggelse", "Hyttefelt", "Hotell", "Pensjonat",
                   "Serveringssted", "Alpinanlegg", "Campingplass", "Badeplass", "Utsiktspunkt", "Severdighet", "Varde", "Fyrstasjon", "Innsjø", "Vann", "Tjern", "Foss", "Isbre", "Øy"}
LAND = {"Haug", "Høyde", "Ås", "Hei", "Berg", "Egg", "Rygg", "Hammar", "Stup", "Skar", "Dal", "Botn", "Juv", "Li", "Vidde", "Slette", "Myr", "Skog", "Mo", "Nes", "Halvøy", "Holme", "Vik", "Strand", "Eid",
        "Dam", "Del av vann", "Del av innsjø", "Nes i sjø", "Vik i sjø", "Strand i sjø", "Øy i sjø", "Halvøy i sjø", "Friluftsområde", "Park"}  # these say less, so they must be this much closer:
CLOSER = 250
NEAR = 500  # metres. Also how close to the start or finish a place may be before it's kept private


def named(s, places):
    """The workout with Magni's own name, or Garmin's when there's nothing better."""
    if s["sport"] == "Run" and s["km"]:
        zones = s.get("zones") or []
        easy, hard = (sum(z) / (sum(zones) or 1) for z in (zones[:2], zones[3:]))
        effort = "run" if not s.get("hr") or not sum(zones) else "hard" if hard >= .3 else "easy" if easy >= .6 else "steady"
        return {**s, "name": f"{round(s['km'], 0 if s['km'] >= 1 else 1):g} km {effort}"}
    place = places.get(str(s["id"]))
    return {**s, "name": f"{place} {OUTINGS[s['sport']]}"} if place and s["sport"] in OUTINGS else s


def metres(a, b):
    return math.hypot(a[0] - b[0], (a[1] - b[1]) * math.cos(math.radians(a[0]))) * 111_200


def turning_points(track):
    """Where the trip went: the place farthest from both ends, and the highest one if that's somewhere else. Nothing near the ends, which may be home."""
    route = track["route"]
    if not route:
        return None, None
    away = lambda p: min(metres(p[1:], route[0][1:]), metres(p[1:], route[-1][1:]))
    far, high = max(route, key=away), max((p for p in track["points"] if p[4] is not None), key=lambda p: p[4], default=None)
    top = min(route, key=lambda p: abs(p[0] - high[0])) if high else None
    return [p and away(p) > NEAR and tuple(round(v, 4) for v in p[1:]) or None for p in (far, top)]


def around(point):
    """Kartverket's names near a point, nearest first. Outside Norway there are none."""
    q = urllib.parse.urlencode({"nord": point[0], "ost": point[1], "koordsys": 4258, "radius": NEAR, "treffPerSide": 500})
    found = json.loads(http("GET", f"https://ws.geonorge.no/stedsnavn/v1/punkt?{q}", {"User-Agent": "personal-training-dashboard/1.0"})).get("navn") or []
    out = []
    for n in sorted(found, key=lambda n: n["meterFraPunkt"]):
        names = [x for x in n["stedsnavn"] if x.get("navnestatus") == "hovednavn"]
        if names and n.get("stedstatus") == "aktiv":
            out.append((n["meterFraPunkt"], n["navneobjekttype"], next((x for x in names if x.get("språk") == "Norsk"), names[0])["skrivemåte"]))
    return out


def place(track):
    """The name of where a trip went, or "" when there's no good one."""
    far, top = turning_points(track)
    at_top = around(top) if top else []
    at_far = at_top if far == top else around(far) if far else []
    summit = next((name for m, kind, name in at_top if kind in SUMMITS and m <= 250), None)
    return summit or min(((m + CLOSER * (kind in LAND), name) for m, kind, name in at_far if kind in GOALS | LAND), default=(0, ""))[1]
