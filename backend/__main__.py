"""Index new photos, then serve the app on the local network."""
import argparse
import socket
import sys
import traceback

import qrcode
import uvicorn

from . import config, db
from .scan import scan


def lan_ip() -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.168.255.255", 1))  # sends nothing; picks the outgoing interface
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def main():
    ap = argparse.ArgumentParser(prog="python -m backend")
    ap.add_argument("--port", type=int, default=8420)
    ap.add_argument("--pin", help="change the shared PIN (signs everyone out)")
    ap.add_argument("--photos", help="photo folder; remembered for next time")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if not (config.ROOT / "frontend" / "dist" / "index.html").exists():
        raise SystemExit("The web page isn't built yet. Start with run.cmd, or run: cd frontend && npm install && npm run build")
    if args.pin is not None and len(args.pin.strip()) < 4:
        raise SystemExit("Use a PIN of at least 4 characters.")
    with socket.socket() as probe:
        probe.settimeout(1)
        if probe.connect_ex(("127.0.0.1", args.port)) == 0:
            raise SystemExit(f"Port {args.port} is in use, so the app is probably already running: "
                             f"http://{lan_ip()}:{args.port}\nClose its window first, or add --port {args.port + 1}")
    cfg = config.load(args.pin.strip() if args.pin else None)
    config.use_photos(args.photos)
    con = db.connect()
    db.backup(con)
    scan(con)
    con.close()
    url = f"http://{lan_ip()}:{args.port}"
    qr = qrcode.QRCode(border=1)
    qr.add_data(url)
    qr.print_ascii(invert=True)
    print(f"\n  Open:  {url}\n  PIN:   {cfg['pin']}\n\n  Keep this window open. Ctrl+C stops the app.\n", flush=True)
    uvicorn.run("backend.app:app", host="0.0.0.0", port=args.port, log_level="warning")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        config.DATA.mkdir(parents=True, exist_ok=True)
        (config.DATA / "error.log").write_text(traceback.format_exc(), encoding="utf-8")
        raise
