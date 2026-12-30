"""Downloads the face models the first time they're needed."""
import hashlib
import urllib.request
import zipfile

from . import config

URL = "https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip"
SHA256 = {
    "det_10g.onnx": "5838f7fe053675b1c7a08b633df49e7af5495cee0493c7dcf6697200b85b5b91",
    "w600k_r50.onnx": "4c06341c33c2ca1f86781dab0e829f88ad5b64be9fba56e56bc9ebdefc619e43",
}


def _download(url: str, dest) -> None:
    with urllib.request.urlopen(url, timeout=30) as res, dest.open("wb") as out:
        total, done, shown = int(res.headers.get("Content-Length") or 0), 0, -1
        while chunk := res.read(1 << 20):
            out.write(chunk)
            done += len(chunk)
            if total and (step := done * 10 // total) > shown:
                shown = step
                print(f"  {step * 10}%", flush=True)
        if total and done != total:
            raise OSError("the connection closed early")


def ensure_models() -> None:
    missing = [name for name in SHA256 if not (config.MODELS / name).is_file()]
    if not missing:
        return
    print("Downloading the InsightFace face models (about 280 MB, first time only).\n"
          "They are licensed for non-commercial use only.", flush=True)
    config.MODELS.mkdir(parents=True, exist_ok=True)
    archive = config.MODELS / "download.zip"
    try:
        _download(URL, archive)
        with zipfile.ZipFile(archive) as z:
            for name in missing:
                data = z.read(name)
                if hashlib.sha256(data).hexdigest() != SHA256[name]:
                    raise ValueError(f"{name} isn't the expected file")
                # Rename last, so an interrupted run never leaves a half-written model behind.
                part = config.MODELS / f"{name}.part"
                part.write_bytes(data)
                part.replace(config.MODELS / name)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as e:
        raise SystemExit(f"Couldn't get the face models: {e}\nCheck the internet connection and start again, or download\n"
                         f"{URL}\nand unzip it into {config.MODELS}")
    finally:
        archive.unlink(missing_ok=True)
