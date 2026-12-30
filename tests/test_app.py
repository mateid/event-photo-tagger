import hashlib
import io
import zipfile

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageFilter

from backend import app as appmod
from backend import config, db, models
from backend.scan import clarity, scan

RNG = np.random.default_rng(0)
PEOPLE = [v / np.linalg.norm(v) for v in RNG.normal(size=(3, 512))]
# photo number -> people in it; the photo number is encoded in the pixel colour
CAST = {1: [0, 1], 2: [0], 3: [0, 1, 2], 4: [1], 5: [2], 6: []}


class FakeEngine:
    def analyze(self, img):
        n = round(int(img[0, 0, 0]) / 20)
        out = []
        for slot, who in enumerate(CAST[n]):
            v = PEOPLE[who] + RNG.normal(size=512) * 0.01
            x = 50 + slot * 120
            out.append(dict(box=np.array([x, 50, x + 80, 150.0]), score=0.9, norm=22.0,
                            embedding=(v / np.linalg.norm(v)).astype(np.float32)))
        return out


def make(path, n):
    path.parent.mkdir(exist_ok=True)
    Image.new("RGB", (600, 400), (n * 20, 90, 90)).save(path, quality=95)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA", tmp_path / "data")
    monkeypatch.setattr(config, "PHOTOS", tmp_path / "photos")
    monkeypatch.setattr("backend.grouping.LOW_CLARITY", -1)
    monkeypatch.setattr(appmod, "DEFAULT_BLUR", 0)  # plain-colour test images have no detail
    config.PHOTOS.mkdir()
    for n in CAST:
        make(config.PHOTOS / ("A" if n < 4 else "B") / f"p-{n}.jpg", n)
    con = db.connect()
    scan(con, FakeEngine)
    con.close()
    return tmp_path


@pytest.fixture
def api(env):
    with TestClient(appmod.app) as c:
        assert c.get("/api/state").status_code == 401
        assert c.get("/api/img/thumb/1").status_code == 401
        assert c.post("/api/login", json={"pin": "nope"}).status_code == 403
        assert c.post("/api/login", json={"pin": config.load()["pin"]}).status_code == 200
        yield c


def post(c, path, client="a", **body):
    r = c.post("/api" + path, json={"client": client, **body})
    assert r.status_code == 200, r.text
    return r.json()


def label_all(c, names=("Ann", "Bob", "Cy")):
    """Answer every question correctly, using the stored embeddings as truth."""
    con, asked = appmod.S.con, 0
    while (g := post(c, "/queue/next")["group"]):
        ids = [f["id"] for f in g["faces"]]
        who = {int(np.argmax([np.frombuffer(con.execute("SELECT embedding FROM faces WHERE id=?", (i,)).fetchone()[0], "f4") @ p
                              for p in PEOPLE])) for i in ids}
        assert len(who) == 1, "a group mixed two people"
        post(c, "/label", face_ids=ids, action="name", name=names[who.pop()], only_new=True)
        asked += 1
    return asked


def names(c, **q):
    return [p["name"] for p in c.get("/api/photos", params=q).json()]


def test_label_and_search(api):
    assert label_all(api) == 3
    pid = {p["name"]: p["id"] for p in api.get("/api/state").json()["people"]}
    a, b = pid["Ann"], pid["Bob"]
    assert names(api, people=str(a)) == ["p-1.jpg", "p-2.jpg", "p-3.jpg"]
    assert names(api, people=f"{a},{b}", mode="all") == ["p-1.jpg", "p-3.jpg"]
    assert names(api, people=f"{a},{b}", mode="any") == ["p-1.jpg", "p-2.jpg", "p-3.jpg", "p-4.jpg"]
    assert names(api, people=str(b), folder="B") == ["p-4.jpg"]
    assert names(api, untagged=True) == ["p-6.jpg"]
    z = zipfile.ZipFile(io.BytesIO(api.get("/api/zip", params={"people": f"{a},{b}"}).content))
    assert z.testzip() is None and sorted(z.namelist()) == ["A/p-1.jpg", "A/p-3.jpg"]
    assert z.read("A/p-1.jpg") == (config.PHOTOS / "A/p-1.jpg").read_bytes()


def test_two_devices_get_different_groups_and_do_not_overwrite(api):
    a = {f["id"] for f in post(api, "/queue/next", "a")["group"]["faces"]}
    b = {f["id"] for f in post(api, "/queue/next", "b")["group"]["faces"]}
    assert a and b and not a & b
    post(api, "/label", "b", face_ids=list(a), action="name", name="First", only_new=True)
    r = post(api, "/label", "a", face_ids=list(a), action="name", name="Second", only_new=True)
    assert r["saved"] == 0 and r["conflicts"] == len(a)
    assert [p["name"] for p in api.get("/api/state").json()["people"]] == ["First"]


def test_suggest_reject_and_undo(api):
    g = post(api, "/queue/next")["group"]
    ids = [f["id"] for f in g["faces"]]
    pid = post(api, "/label", face_ids=ids[:1], action="name", name="Ann")["person_id"]
    g = post(api, "/queue/next")["group"]
    assert g["kind"] == "suggest" and g["person_id"] == pid and {f["id"] for f in g["faces"]} == set(ids[1:])
    post(api, "/label", face_ids=ids[1:], action="reject", person_id=pid)
    assert post(api, "/queue/next")["group"]["kind"] == "cluster"
    post(api, "/undo")
    assert post(api, "/queue/next")["group"]["kind"] == "suggest"
    post(api, "/undo")
    s = api.get("/api/state?client=a").json()
    assert s["people"] == [] and s["left"] == 8 and not s["can_undo"]


def test_skip_moves_on_then_comes_back(api):
    seen = []
    for _ in range(4):
        ids = [f["id"] for f in post(api, "/queue/next")["group"]["faces"]]
        seen.append(tuple(sorted(ids)))
        post(api, "/queue/skip", face_ids=ids)
    assert len(set(seen[:3])) == 3 and seen[3] == seen[0]


def test_manual_tag_merge_rename_and_undo(api):
    label_all(api)
    people = {p["name"]: p for p in api.get("/api/state").json()["people"]}
    empty = next(p["id"] for p in api.get("/api/photos").json() if p["name"] == "p-6.jpg")
    tag = post(api, f"/photos/{empty}/tags", name="Dee", box=dict(x=.1, y=.1, w=.3, h=.3))
    loose = post(api, f"/photos/{empty}/tags", person_id=people["Ann"]["id"])
    assert names(api, people=f"{tag['person_id']},{people['Ann']['id']}") == ["p-6.jpg"]
    assert api.get(f"/api/img/face/{tag['id']}").status_code == 200
    post(api, f"/tags/{loose['id']}/delete")
    post(api, "/undo")
    assert "p-6.jpg" in names(api, people=str(people["Ann"]["id"]))
    post(api, f"/people/{people['Bob']['id']}/remove", into=people["Ann"]["id"])
    assert len(names(api, people=str(people["Ann"]["id"]))) == 5
    post(api, "/undo")
    assert names(api, people=str(people["Bob"]["id"])) == ["p-1.jpg", "p-3.jpg", "p-4.jpg"]
    url = f"/api/people/{people['Bob']['id']}"
    assert api.patch(url, json={"client": "a", "name": "ann"}).status_code == 409
    assert api.patch(url, json={"client": "a", "name": "Bobby"}).status_code == 200
    post(api, "/undo")
    assert "Bob" in [p["name"] for p in api.get("/api/state").json()["people"]]


def test_rescan_keeps_labels_and_never_changes_photos(env):
    def digest():
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in config.PHOTOS.rglob("*.jpg")}
    before = digest()
    with TestClient(appmod.app) as c:
        c.post("/api/login", json={"pin": config.load()["pin"]})
        label_all(c)
    Image.new("RGB", (600, 400), (40, 200, 90)).save(config.PHOTOS / "B/p-7.jpg", quality=95)  # new
    (config.PHOTOS / "A/p-1.jpg").rename(config.PHOTOS / "B/renamed-1.jpg")            # moved
    make(config.PHOTOS / "A/p-3.jpg", 3)
    Image.new("RGB", (600, 400), (60, 10, 10)).save(config.PHOTOS / "A/p-3.jpg")       # edited
    (config.PHOTOS / "A/p-2.jpg").unlink()                                             # deleted
    con = db.connect()
    scan(con, FakeEngine)
    con.close()
    with TestClient(appmod.app) as c:
        c.post("/api/login", json={"pin": config.load()["pin"]})
        ann = next(p["id"] for p in c.get("/api/state").json()["people"] if p["name"] == "Ann")
        assert names(c, people=str(ann)) == ["p-3.jpg", "renamed-1.jpg"]
        assert c.get("/api/state").json()["left"] == 1  # only the new photo's face
    after = digest()
    assert after["p-4.jpg"] == before["p-4.jpg"] and after["renamed-1.jpg"] == before["p-1.jpg"]


def test_pin_lockout_and_change(env):
    with TestClient(appmod.app) as c:
        codes = [c.post("/api/login", json={"pin": "x"}).status_code for _ in range(11)]
        assert codes == [403] * 10 + [429]
    old = config.load()
    new = config.load("4321")
    assert new["pin"] == "4321" and new["secret"] != old["secret"] and config.load() == new


def test_blur_limit_hides_faces_until_moved_back(api):
    ids = [f[0] for f in api.get("/api/blur").json()["faces"]]
    appmod.S.con.executemany("UPDATE faces SET clarity=? WHERE id=?", [(.1 if i in ids[:3] else .3, i) for i in ids])
    assert api.post("/api/blur", json={"cutoff": .2}).status_code == 200
    s = api.get("/api/state").json()
    assert (s["left"], s["blurry"], s["total"]) == (5, 3, 5)
    asked = set()
    while (g := post(api, "/queue/next")["group"]):
        asked |= {f["id"] for f in g["faces"]}
        post(api, "/label", face_ids=[f["id"] for f in g["faces"]], action="unknown")
    assert asked == set(ids[3:])
    api.post("/api/blur", json={"cutoff": 0})
    assert api.get("/api/state").json()["left"] == 3 and post(api, "/queue/next")["group"]


def test_clarity_measures_blur_not_darkness():
    noise = Image.fromarray(np.random.default_rng(1).integers(0, 255, (28, 28), np.uint8)).resize((220, 220))
    dark = noise.point(lambda v: v // 3)
    assert clarity(noise.filter(ImageFilter.GaussianBlur(12))) < clarity(dark) * 0.7
    assert abs(clarity(dark) - clarity(noise)) < clarity(noise) * 0.25


def test_photo_folder_is_remembered(env):
    with pytest.raises(SystemExit):
        config.use_photos()
    config.use_photos(str(env / "photos"))
    config.use_photos()
    assert config.PHOTOS == (env / "photos").resolve() and config.load()["pin"]


def test_index_from_before_the_blur_slider_is_upgraded(env):
    con = db.connect()
    con.execute("ALTER TABLE faces DROP COLUMN clarity")
    con.execute("ALTER TABLE faces ADD COLUMN sharp REAL")
    con.commit()
    con.close()
    con = db.connect()
    scan(con, FakeEngine)
    assert con.execute("SELECT COUNT(*) FROM faces WHERE clarity IS NULL").fetchone()[0] == 0
    con.close()


def test_models_download_is_checked_and_leaves_nothing_behind(tmp_path, monkeypatch):
    good = {"det_10g.onnx": b"detector", "w600k_r50.onnx": b"recognizer"}
    archive = tmp_path / "models.zip"
    with zipfile.ZipFile(archive, "w") as z:
        for name, data in good.items():
            z.writestr(name, data)
    monkeypatch.setattr(config, "MODELS", tmp_path / "models")
    monkeypatch.setattr(models, "URL", archive.as_uri())
    with pytest.raises(SystemExit, match="isn't the expected file"):
        models.ensure_models()
    assert list(config.MODELS.iterdir()) == []
    monkeypatch.setattr(models, "SHA256", {n: hashlib.sha256(d).hexdigest() for n, d in good.items()})
    models.ensure_models()
    assert {p.name: p.read_bytes() for p in config.MODELS.iterdir()} == good
    monkeypatch.setattr(models, "URL", "file:///nowhere")
    models.ensure_models()  # already there: no download
