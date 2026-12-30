"""Index the photo folder. Photos are only ever opened for reading."""
import hashlib
import io
import time
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np
from PIL import Image, ImageOps

from . import config, db

EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
THUMB, PREVIEW, FACE = 480, 1920, 220


def cache(kind: str, id_: int):
    folder = config.DATA / "cache" / kind
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{id_}.jpg"


def load_image(data: bytes) -> Image.Image:
    return ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")


def clarity(crop: Image.Image) -> float:
    """How crisp a face looks: strength of its sharpest edges relative to its contrast.

    About 0.1 is a smudge and 0.35 is crisp. Dividing by contrast keeps dark faces from counting as blurry.
    """
    edge = FACE // 5
    grey = np.asarray(crop.convert("L"), np.float32)[edge:-edge, edge:-edge]
    grey = cv2.GaussianBlur(grey, (0, 0), 1)  # so camera noise doesn't count as detail
    slope = np.hypot(cv2.Sobel(grey, cv2.CV_32F, 1, 0), cv2.Sobel(grey, cv2.CV_32F, 0, 1)) / 8
    return float(np.percentile(slope, 95) / (grey.std() + 4))


def save_face(img: Image.Image, face_id: int, x, y, w, h) -> float:
    """Save a square crop with some context around a relative box; returns its clarity."""
    W, H = img.size
    side = max(w * W, h * H) * 1.5
    cx, cy = (x + w / 2) * W, (y + h / 2) * H
    box = tuple(round(v) for v in (cx - side / 2, cy - side / 2, cx + side / 2, cy + side / 2))
    crop = img.crop(box).resize((FACE, FACE), Image.LANCZOS)
    crop.save(cache("face", face_id), quality=85)
    return clarity(crop)


def _prepare(path):
    data = path.read_bytes()
    img = load_image(data)
    preview = img.copy()
    preview.thumbnail((PREVIEW, PREVIEW), Image.LANCZOS)
    thumb = preview.copy()
    thumb.thumbnail((THUMB, THUMB), Image.LANCZOS)
    return hashlib.sha1(data).hexdigest(), img, preview, thumb


def _iou(a, b) -> float:
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    inter = max(w, 0) * max(h, 0)
    return inter / (a[2] * a[3] + b[2] * b[3] - inter)


def _store(con, engine, rel, stat, prepared) -> int:
    sha1, img, preview, thumb = prepared
    W, H = img.size
    meta = (rel.as_posix(), rel.parent.as_posix() if rel.parent.name else "", rel.name,
            W, H, stat.st_size, stat.st_mtime, sha1)
    row = con.execute("SELECT id, sha1 FROM photos WHERE path=?", (rel.as_posix(),)).fetchone()
    if row is None:  # moved or renamed file: keep its labels
        row = con.execute("SELECT id, sha1 FROM photos WHERE sha1=? AND missing=1", (sha1,)).fetchone()
    if row:
        con.execute("UPDATE photos SET path=?,folder=?,name=?,width=?,height=?,size=?,mtime=?,sha1=?,missing=0"
                    " WHERE id=?", (*meta, row["id"]))
        if row["sha1"] == sha1:
            return 0
        pid = row["id"]
    else:
        pid = con.execute("INSERT INTO photos(path,folder,name,width,height,size,mtime,sha1)"
                          " VALUES(?,?,?,?,?,?,?,?)", meta).lastrowid
    preview.save(cache("preview", pid), quality=86)
    thumb.save(cache("thumb", pid), quality=80)
    known = [tuple(r) for r in con.execute("SELECT x,y,w,h FROM faces WHERE photo_id=? AND x IS NOT NULL", (pid,))]
    added = 0
    for f in engine.analyze(np.asarray(img)):
        x0, y0, x1, y1 = np.clip(f["box"] / [W, H, W, H], 0, 1).tolist()
        box = (x0, y0, x1 - x0, y1 - y0)
        if box[2] <= 0 or box[3] <= 0 or any(_iou(box, k) > 0.5 for k in known):
            continue
        fid = con.execute("INSERT INTO faces(photo_id,x,y,w,h,px,score,norm,embedding) VALUES(?,?,?,?,?,?,?,?,?)",
                          (pid, *box, max(box[2] * W, box[3] * H), f["score"], f["norm"],
                           f["embedding"].tobytes())).lastrowid
        con.execute("UPDATE faces SET clarity=? WHERE id=?", (save_face(img, fid, *box), fid))
        added += 1
    return added


def fill_clarity(con) -> None:
    ids = [r["id"] for r in con.execute("SELECT id FROM faces WHERE clarity IS NULL AND manual=0")]
    for fid in ids:
        if cache("face", fid).is_file():
            with Image.open(cache("face", fid)) as crop:
                con.execute("UPDATE faces SET clarity=? WHERE id=?", (clarity(crop), fid))
    con.commit()


def scan(con, engine_factory=None) -> None:
    if not config.PHOTOS.is_dir():
        raise SystemExit(f"Photo folder not found: {config.PHOTOS}")
    fill_clarity(con)
    files = {p.relative_to(config.PHOTOS): p.stat() for p in config.PHOTOS.rglob("*")
             if p.suffix.lower() in EXTENSIONS and p.is_file()}
    present = {r.as_posix() for r in files}
    rows = {r["path"]: r for r in con.execute("SELECT path,size,mtime,missing FROM photos")}
    con.executemany("UPDATE photos SET missing=1 WHERE path=?", [(p,) for p in rows if p not in present])
    con.commit()
    todo = [r for r, s in sorted(files.items())
            if (k := rows.get(r.as_posix())) is None or k["missing"]
            or (k["size"], k["mtime"]) != (s.st_size, s.st_mtime)]
    if not todo:
        print(f"Index is up to date ({len(files)} photos).")
        return
    print(f"Indexing {len(todo)} of {len(files)} photos...", flush=True)
    if engine_factory is None:
        from .faces import FaceEngine as engine_factory
        from .models import ensure_models
        ensure_models()
    engine, start, faces, failed = engine_factory(), time.time(), 0, 0
    with ThreadPoolExecutor(8) as pool:
        for at in range(0, len(todo), 16):  # small batches keep memory bounded
            batch = todo[at : at + 16]
            for rel, job in [(r, pool.submit(_prepare, config.PHOTOS / r)) for r in batch]:
                try:
                    faces += _store(con, engine, rel, files[rel], job.result())
                    con.commit()
                except Exception as e:  # one bad file shouldn't stop the rest
                    con.rollback()
                    failed += 1
                    print(f"  skipped {rel}: {e}", flush=True)
            print(f"  {min(at + 16, len(todo))}/{len(todo)} photos, {faces} new faces", flush=True)
    if failed == len(todo) and failed > 1:
        raise SystemExit("Every photo failed to index; see the errors above.")
    print(f"Done in {time.time() - start:.0f}s" + (f", {failed} failed" if failed else ""))


if __name__ == "__main__":
    config.use_photos()
    scan(db.connect())
