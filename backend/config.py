import json
import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("EVENT_DATA", ROOT / "data"))
PHOTOS = Path()  # set by use_photos()
MODELS = ROOT / "data" / "models" / "buffalo_l"


def use_photos(folder: str | None = None) -> None:
    """Choose the photo folder: argument (remembered), then EVENT_PHOTOS, then the remembered one."""
    global PHOTOS
    cfg = load()
    if folder:
        path = Path(folder).expanduser().resolve()
        if not path.is_dir():
            raise SystemExit(f"Photo folder not found: {path}")
        cfg["photos"] = str(path)
        (DATA / "config.json").write_text(json.dumps(cfg, indent=2))
    chosen = folder or os.environ.get("EVENT_PHOTOS") or cfg.get("photos")
    if not chosen:
        raise SystemExit("Which photos? The first time, start with:  .\\run.ps1 --photos \"D:\\my-photos\"")
    PHOTOS = Path(chosen).expanduser().resolve()


def load(pin: str | None = None) -> dict:
    """Shared PIN and cookie-signing secret, created on first run."""
    DATA.mkdir(parents=True, exist_ok=True)
    path = DATA / "config.json"
    cfg = json.loads(path.read_text()) if path.exists() else {}
    changed = False
    if pin and pin != cfg.get("pin"):
        # A new secret signs out every device that used the old PIN.
        cfg.update(pin=pin, secret=secrets.token_hex(32))
        changed = True
    if "pin" not in cfg:
        cfg.update(pin=f"{secrets.randbelow(10**6):06d}", secret=secrets.token_hex(32))
        changed = True
    if changed:
        path.write_text(json.dumps(cfg, indent=2))
    return cfg
