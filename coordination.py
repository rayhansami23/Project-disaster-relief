"""Temporary, opt-in coordination for clients connected to one ATLAS instance."""
import math
import secrets
from threading import Lock
from time import monotonic

members = {}
lock = Lock()


def distance(a, b):
    lat, lon, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2-lat)/2)**2 + math.cos(lat)*math.cos(lat2)*math.sin((lon2-lon)/2)**2
    return 7918 * math.asin(min(1, math.sqrt(h)))


def coordinate(data):
    now = monotonic()
    with lock:
        for key in list(members):
            if members[key]["expires"] <= now:
                del members[key]
        op = data.get("op")
        if op in ("volunteer", "rescue"):
            lat, lon, radius = (float(data[k]) for k in ("lat", "lon", "radius"))
            if not (-90 <= lat <= 90 and -180 <= lon <= 180 and 5 <= radius <= 100):
                raise ValueError("Check your location and radius.")
            contact = data.get("contact", "")
            if not isinstance(contact, str) or len(contact) > 150 or len(members) >= 500:
                raise ValueError("Unable to register.")
            key = secrets.token_urlsafe(32)
            members[key] = dict(op=op, point=(lat, lon), radius=radius, contact=contact,
                                expires=now+1800, id=secrets.token_urlsafe(12), replies=set())
            return {"key": key}
        row = members.get(data.get("key"))
        if not row:
            raise ValueError("Session expired. Share again to reconnect.")
        if op == "stop":
            del members[data["key"]]
            return {}
        matches = []
        for other in members.values():
            if row["op"] == other["op"] or distance(row["point"], other["point"]) > min(row["radius"], other["radius"]):
                continue
            if row["op"] == "volunteer":
                if op == "reply" and data.get("id") == other["id"]:
                    other["replies"].add(row["id"])
                matches.append(dict(id=other["id"], point=other["point"], replied=row["id"] in other["replies"]))
            elif other["id"] in row["replies"]:
                matches.append(dict(contact=other["contact"]))
        return {"matches": matches}
