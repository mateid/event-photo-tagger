import hashlib
import hmac
import io
import json
import re
import threading
import time
import zipfile
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import config, db
from .grouping import Grouper
from .scan import cache, load_image, save_face

LEASE = 120          # seconds a group stays reserved for the device showing it
COOKIE = "event_photos"
DEFAULT_BLUR = 0.15   # faces with less clarity than this are skipped until someone moves the slider
lock = threading.RLock()


class State:
    con = None
    cfg: dict = {}
    grouper: Grouper
    leases: dict[str, tuple[float, set[int]]] = {}
    skipped: dict[str, set[int]] = {}
    attempts: dict[str, list[float]] = {}


S = State()


@asynccontextmanager
async def lifespan(_):
    S.cfg = config.load()
    S.con = db.connect()
    S.grouper = Grouper(S.con)
    S.leases, S.skipped, S.attempts = {}, {}, {}
    yield
    S.con.close()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


def token() -> str:
    return hmac.new(S.cfg["secret"].encode(), b"event-photos-session", hashlib.sha256).hexdigest()


@app.middleware("http")
async def require_pin(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/") and path != "/api/login":
        if not hmac.compare_digest(request.cookies.get(COOKIE, "").encode(), token().encode()):
            return Response(status_code=401)
    return await call_next(request)


class Login(BaseModel):
    pin: str


@app.post("/api/login")
def login(body: Login, request: Request, response: Response):
    now, ip = time.time(), request.client.host if request.client else "?"
    with lock:
        recent = [t for t in S.attempts.get(ip, []) if now - t < 300]
        if len(recent) >= 10:
            raise HTTPException(429, "Too many tries. Wait a few minutes.")
        if not hmac.compare_digest(body.pin.strip().encode(), S.cfg["pin"].encode()):
            S.attempts[ip] = recent + [now]
            raise HTTPException(403, "Wrong PIN")
        S.attempts.pop(ip, None)
    response.set_cookie(COOKIE, token(), max_age=180 * 86400, httponly=True, samesite="strict")
    return {"ok": True}


# ---------- helpers ----------

def rows(sql, args=()):
    return [dict(r) for r in S.con.execute(sql, args)]


def marks(ids):
    return ",".join("?" * len(ids))


def snapshot(ids):
    return {r["id"]: [r["status"], r["person_id"]]
            for r in S.con.execute(f"SELECT id,status,person_id FROM faces WHERE id IN ({marks(ids)})", ids)}


def record(client, **data):
    S.con.execute("INSERT INTO history(client,data) VALUES(?,?)", (client, json.dumps(data)))


def person_for(person_id, name) -> tuple[int, bool]:
    if person_id is not None:
        if not S.con.execute("SELECT 1 FROM people WHERE id=?", (person_id,)).fetchone():
            raise HTTPException(409, "That person no longer exists")
        return person_id, False
    name = " ".join((name or "").split())
    if not name:
        raise HTTPException(422, "Enter a name")
    row = S.con.execute("SELECT id FROM people WHERE name=?", (name,)).fetchone()
    if row:
        return row["id"], False
    return S.con.execute("INSERT INTO people(name) VALUES(?)", (name,)).lastrowid, True


def people():
    # Cover = the clearest confirmed face.
    return rows("""
      SELECT p.id, p.name, COUNT(f.id) faces, COUNT(DISTINCT f.photo_id) photos,
        (SELECT id FROM faces WHERE person_id=p.id AND x IS NOT NULL ORDER BY COALESCE(norm,0) DESC LIMIT 1) cover
      FROM people p LEFT JOIN (SELECT f.* FROM faces f JOIN photos ph ON ph.id=f.photo_id AND ph.missing=0) f
        ON f.person_id=p.id
      GROUP BY p.id ORDER BY photos DESC, p.name""")


# ---------- overall state ----------

def blur_cutoff() -> float:
    row = S.con.execute("SELECT value FROM settings WHERE key='blur'").fetchone()
    return row["value"] if row else DEFAULT_BLUR


@app.get("/api/blur")
def get_blur():
    """Every detected face, blurriest first, so the slider can preview any position."""
    with lock:
        return {"cutoff": blur_cutoff(), "faces": [[r["id"], round(r["clarity"], 4), r["status"] == "new"] for r in rows(
            "SELECT f.id, clarity, status FROM faces f JOIN photos p ON p.id=f.photo_id"
            " WHERE missing=0 AND manual=0 AND clarity IS NOT NULL ORDER BY clarity")]}


class Blur(BaseModel):
    cutoff: float = Field(ge=0, le=1)


@app.post("/api/blur")
def set_blur(body: Blur):
    with lock, S.con:
        S.con.execute("INSERT OR REPLACE INTO settings VALUES('blur',?)", (body.cutoff,))
    return {"ok": True}


@app.get("/api/state")
def state(client: str = ""):
    with lock:
        left, blurry = S.con.execute(
            "SELECT COUNT(*) FILTER (WHERE NOT blurry), COUNT(*) FILTER (WHERE blurry) FROM ("
            "SELECT COALESCE(clarity, 1)<? blurry FROM faces f JOIN photos p ON p.id=f.photo_id"
            " WHERE status='new' AND missing=0)", (blur_cutoff(),)).fetchone()
        total = S.con.execute("SELECT COUNT(*) FROM faces f JOIN photos p ON p.id=f.photo_id"
                              " WHERE missing=0 AND manual=0").fetchone()[0]
        return {"people": people(), "left": left, "blurry": blurry, "total": total - blurry,
                "folders": [r["folder"] for r in rows("SELECT DISTINCT folder FROM photos WHERE missing=0 ORDER BY 1")],
                "can_undo": S.con.execute("SELECT 1 FROM history WHERE client=? LIMIT 1", (client,)).fetchone() is not None}


# ---------- labeling queue ----------

class Client(BaseModel):
    client: str = Field(min_length=1, max_length=64)


class Faces(Client):
    face_ids: list[int] = Field(max_length=5000)


@app.post("/api/queue/next")
def queue_next(body: Client):
    with lock:
        now = time.time()
        S.leases = {c: v for c, v in S.leases.items() if v[0] > now and c != body.client}
        busy = set().union(*(v[1] for v in S.leases.values()))
        groups = S.grouper.groups(S.con, busy, blur_cutoff())
        skipped = S.skipped.setdefault(body.client, set())
        fresh = [g for g in groups if sum(f in skipped for f in g["face_ids"]) * 2 < len(g["face_ids"])]
        if groups and not fresh:  # went through everything: offer the skipped ones again
            skipped.clear()
            fresh = groups
        if not fresh:
            return {"group": None, "groups_left": 0, "busy": len(busy)}
        g = fresh[0]
        S.leases[body.client] = (now + LEASE, set(g["face_ids"]))
        photo = {r["id"]: r["photo_id"] for r in rows(
            f"SELECT id,photo_id FROM faces WHERE id IN ({marks(g['face_ids'])})", g["face_ids"])}
        g["faces"] = [{"id": f, "photo_id": photo[f]} for f in g.pop("face_ids")]
        return {"group": g, "groups_left": sum(not g["low"] for g in groups), "busy": len(busy)}


@app.post("/api/queue/ping")
def queue_ping(body: Client):
    with lock:
        if body.client in S.leases:
            S.leases[body.client] = (time.time() + LEASE, S.leases[body.client][1])
    return {"ok": True}


@app.post("/api/queue/release")
def queue_release(body: Client):
    with lock:
        S.leases.pop(body.client, None)
    return {"ok": True}


@app.post("/api/queue/skip")
def queue_skip(body: Faces):
    with lock:
        S.skipped.setdefault(body.client, set()).update(body.face_ids)
    return {"ok": True}


class Label(Faces):
    action: Literal["name", "unknown", "ignored", "new", "reject"]
    person_id: int | None = None
    name: str | None = Field(None, max_length=80)
    rejected: list[int] = Field([], max_length=5000)  # shown alongside, but not this person
    only_new: bool = False                            # don't overwrite what someone else just saved


@app.post("/api/label")
def label(body: Label):
    with lock, S.con:
        before = snapshot(body.face_ids)
        ids = [f for f in before if not body.only_new or before[f][0] == "new"]
        before = {f: before[f] for f in ids}
        created, pid = False, None
        if body.action == "reject":
            pid, ids, before = body.person_id, [], {}
            rejected = body.face_ids
        else:
            rejected = body.rejected
            if body.action == "name" and ids:
                pid, created = person_for(body.person_id, body.name)
            S.con.executemany("UPDATE faces SET status=?, person_id=? WHERE id=?",
                              [("named" if body.action == "name" else body.action, pid, f) for f in ids])
        # Unassigning someone from a face also means "stop suggesting them for it".
        pairs = [(f, pid) for f in rejected] if pid is not None else []
        pairs += [(f, b[1]) for f, b in before.items() if b[1] is not None and b[1] != pid]
        pairs = [p for p in pairs if S.con.execute(
            "INSERT OR IGNORE INTO rejections VALUES(?,?)", p).rowcount]
        cleared = [f for f in ids if pid is not None and S.con.execute(
            "DELETE FROM rejections WHERE face_id=? AND person_id=?", (f, pid)).rowcount]
        if ids or pairs:
            record(body.client, before=before, after=snapshot(ids), rejected=pairs,
                   cleared=[[f, pid] for f in cleared], created=pid if created else None)
        return {"person_id": pid, "saved": len(ids),
                "conflicts": 0 if body.action == "reject" else len(body.face_ids) - len(ids)}


@app.post("/api/undo")
def undo(body: Client):
    with lock, S.con:
        row = S.con.execute("SELECT id,data FROM history WHERE client=? ORDER BY id DESC LIMIT 1",
                            (body.client,)).fetchone()
        if not row:
            raise HTTPException(404, "Nothing to undo")
        d = json.loads(row["data"])
        for pid, name in d.get("removed_people", []):
            S.con.execute("INSERT OR IGNORE INTO people(id,name) VALUES(?,?)", (pid, name))
        if d.get("renamed"):
            pid, old, new = d["renamed"]
            S.con.execute("UPDATE OR IGNORE people SET name=? WHERE id=? AND name=?", (old, pid, new))
        ids = [int(f) for f in d.get("before", {})]
        now = snapshot(ids)
        known = {r["id"] for r in rows("SELECT id FROM people")}
        for f in ids:  # leave faces alone if the other person changed them since
            status, pid = d["before"][str(f)]
            if now.get(f) == d["after"][str(f)] and (pid is None or pid in known):
                S.con.execute("UPDATE faces SET status=?,person_id=? WHERE id=?", (status, pid, f))
        S.con.executemany("DELETE FROM rejections WHERE face_id=? AND person_id=?", d.get("rejected", []))
        S.con.executemany("INSERT OR IGNORE INTO rejections VALUES(?,?)", d.get("cleared", []))
        if d.get("added_face"):
            S.con.execute("DELETE FROM faces WHERE id=? AND manual=1", (d["added_face"],))
        if d.get("deleted_face"):
            f = d["deleted_face"]
            if f["person_id"] in known:
                S.con.execute(f"INSERT INTO faces({','.join(f)}) VALUES({marks(f)})", list(f.values()))
        if d.get("created"):
            S.con.execute("DELETE FROM people WHERE id=? AND NOT EXISTS(SELECT 1 FROM faces WHERE person_id=people.id)",
                          (d["created"],))
        S.con.execute("DELETE FROM history WHERE id=?", (row["id"],))
        S.skipped.get(body.client, set()).difference_update(ids)
    return {"ok": True}


# ---------- people ----------

@app.get("/api/people/{pid}/faces")
def person_faces(pid: int):
    with lock:
        return rows("SELECT f.id, f.photo_id, f.x IS NOT NULL boxed FROM faces f JOIN photos p ON p.id=f.photo_id"
                    " WHERE person_id=? AND missing=0 ORDER BY f.photo_id", (pid,))


class Rename(Client):
    name: str = Field(max_length=80)


@app.patch("/api/people/{pid}")
def rename(pid: int, body: Rename):
    name = " ".join(body.name.split())
    if not name:
        raise HTTPException(422, "Enter a name")
    with lock, S.con:
        old = S.con.execute("SELECT name FROM people WHERE id=?", (pid,)).fetchone()
        if not old:
            raise HTTPException(404)
        if S.con.execute("SELECT 1 FROM people WHERE name=? AND id<>?", (name, pid)).fetchone():
            raise HTTPException(409, f"{name} already exists. Use Merge to combine them.")
        S.con.execute("UPDATE people SET name=? WHERE id=?", (name, pid))
        record(body.client, renamed=[pid, old["name"], name])
    return {"ok": True}


class Remove(Client):
    into: int | None = None  # merge target; None sends the faces back to the queue


@app.post("/api/people/{pid}/remove")
def remove_person(pid: int, body: Remove):
    with lock, S.con:
        person = S.con.execute("SELECT id,name FROM people WHERE id=?", (pid,)).fetchone()
        if not person or body.into == pid:
            raise HTTPException(404)
        if body.into is not None:
            person_for(body.into, None)
        elif S.con.execute("SELECT 1 FROM faces WHERE person_id=? AND manual=1", (pid,)).fetchone():
            raise HTTPException(409, "Remove this person's hand-added tags first")
        ids = [r["id"] for r in rows("SELECT id FROM faces WHERE person_id=?", (pid,))]
        before = snapshot(ids)
        S.con.execute("UPDATE faces SET person_id=?, status=? WHERE person_id=?",
                      (body.into, "new" if body.into is None else "named", pid))
        S.con.execute("DELETE FROM people WHERE id=?", (pid,))
        record(body.client, before=before, after=snapshot(ids), removed_people=[[pid, person["name"]]])
    return {"ok": True}


# ---------- photos ----------

def natural(p):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", p["name"])]


def find_photos(people_: str, mode: str, folder: str | None, untagged: bool = False):
    try:
        ids = sorted({int(p) for p in people_.split(",") if p})
    except ValueError:
        raise HTTPException(422, "Bad people list")
    sql, args = "SELECT id,name,folder,path,width,height FROM photos WHERE missing=0", []
    if folder:
        sql, args = sql + " AND folder=?", args + [folder]
    if ids:
        sql += (f" AND id IN (SELECT photo_id FROM faces WHERE status='named' AND person_id IN ({marks(ids)})"
                " GROUP BY photo_id HAVING COUNT(DISTINCT person_id)>=?)")
        args += [*ids, len(ids) if mode == "all" else 1]
    if untagged:
        sql += " AND id NOT IN (SELECT photo_id FROM faces WHERE status='named')"
    return sorted(rows(sql, args), key=natural)


@app.get("/api/photos")
def photos(people: str = "", mode: Literal["all", "any"] = "all", folder: str = "", untagged: bool = False):
    with lock:
        return [{k: p[k] for k in ("id", "name", "width", "height")} for p in find_photos(people, mode, folder, untagged)]


class ZipStream(io.RawIOBase):
    """Write-only sink so a multi-GB zip streams without a temp file."""
    def __init__(self):
        self.chunks = []

    def writable(self):
        return True

    def write(self, b):
        self.chunks.append(bytes(b))
        return len(b)

    def take(self):
        out, self.chunks = b"".join(self.chunks), []
        return out


@app.get("/api/zip")
def download_zip(people: str = "", mode: Literal["all", "any"] = "all", folder: str = "", untagged: bool = False):
    with lock:
        found = find_photos(people, mode, folder, untagged)

    def stream():
        sink = ZipStream()
        with zipfile.ZipFile(sink, "w", zipfile.ZIP_STORED) as z:
            for p in found:
                src = config.PHOTOS / p["path"]
                if not src.is_file():
                    continue
                with src.open("rb") as f, z.open(zipfile.ZipInfo.from_file(src, p["path"]), "w") as out:
                    while chunk := f.read(1 << 20):
                        out.write(chunk)
                        yield sink.take()
        yield sink.take()

    return StreamingResponse(stream(), media_type="application/zip",
                             headers={"Content-Disposition": 'attachment; filename="event-photos.zip"'})


@app.get("/api/photos/{pid}")
def photo(pid: int):
    with lock:
        found = rows("SELECT id,name,folder,width,height FROM photos WHERE id=? AND missing=0", (pid,))
        if not found:
            raise HTTPException(404)
        return {**found[0], "faces": rows(
            "SELECT id,x,y,w,h,status,person_id,manual, status='new' AND COALESCE(clarity, 1)<? blurry"
            " FROM faces WHERE photo_id=? ORDER BY x", (blur_cutoff(), pid))}


class Box(BaseModel):
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(gt=0, le=1)
    h: float = Field(gt=0, le=1)


class AddTag(Client):
    person_id: int | None = None
    name: str | None = Field(None, max_length=80)
    box: Box | None = None


@app.post("/api/photos/{pid}/tags")
def add_tag(pid: int, body: AddTag):
    with lock, S.con:
        if not S.con.execute("SELECT 1 FROM photos WHERE id=?", (pid,)).fetchone():
            raise HTTPException(404)
        person, created = person_for(body.person_id, body.name)
        if S.con.execute("SELECT 1 FROM faces WHERE photo_id=? AND person_id=?", (pid, person)).fetchone():
            raise HTTPException(409, "Already tagged in this photo")
        b = body.box
        fid = S.con.execute("INSERT INTO faces(photo_id,x,y,w,h,manual,status,person_id) VALUES(?,?,?,?,?,1,'named',?)",
                            (pid, *((b.x, b.y, b.w, b.h) if b else (None,) * 4), person)).lastrowid
        if b:
            save_face(load_image(cache("preview", pid).read_bytes()), fid, b.x, b.y, b.w, b.h)
        record(body.client, added_face=fid, created=person if created else None)
    return {"id": fid, "person_id": person}


@app.post("/api/tags/{fid}/delete")
def delete_tag(fid: int, body: Client):
    """Only hand-added tags are deleted; detected faces are relabeled instead."""
    with lock, S.con:
        row = rows("SELECT * FROM faces WHERE id=? AND manual=1", (fid,))
        if not row:
            raise HTTPException(404)
        row[0].pop("embedding")
        S.con.execute("DELETE FROM faces WHERE id=?", (fid,))
        record(body.client, deleted_face=row[0])
    return {"ok": True}


CACHE = {"Cache-Control": "private, max-age=86400"}


@app.get("/api/img/{kind}/{id_}")
def image(kind: Literal["thumb", "preview", "face"], id_: int):
    path = cache(kind, id_)
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, headers=CACHE)


@app.get("/api/original/{pid}")
def original(pid: int):
    with lock:
        row = S.con.execute("SELECT path,name FROM photos WHERE id=? AND missing=0", (pid,)).fetchone()
    if not row or not (config.PHOTOS / row["path"]).is_file():
        raise HTTPException(404)
    return FileResponse(config.PHOTOS / row["path"], filename=row["name"])


if (config.ROOT / "frontend" / "dist").is_dir():
    app.mount("/", StaticFiles(directory=config.ROOT / "frontend" / "dist", html=True))
