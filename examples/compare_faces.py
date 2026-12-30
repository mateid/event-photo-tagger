"""Compare one face with all the others. Only reads the index. See "Try it yourself" in README.md."""
import sqlite3
import sys
from pathlib import Path

import numpy as np
from PIL import Image

data = Path(__file__).resolve().parent.parent / "data"
con = sqlite3.connect(f"{(data / 'index.db').as_uri()}?mode=ro", uri=True)
rows = con.execute("SELECT id, norm, clarity, embedding FROM faces WHERE embedding IS NOT NULL").fetchall()
ids = [r[0] for r in rows]
faces = np.stack([np.frombuffer(r[3], np.float32) for r in rows])  # one row of 512 numbers per face
rng = np.random.default_rng()

if len(sys.argv) > 1:
    if int(sys.argv[1]) not in ids:
        raise SystemExit(f"No face number {sys.argv[1]}. Try one between {min(ids)} and {max(ids)}.")
    me = ids.index(int(sys.argv[1]))
else:
    me = rng.choice([i for i, r in enumerate(rows) if r[1] > 20])

similarity = faces @ faces[me]          # cosine similarity with every face at once
closest = np.argsort(-similarity)
closest = closest[closest != me][:9]
others = rng.choice(len(ids), 10, replace=False)

print(f"Face {ids[me]}: arrow length {rows[me][1]:.1f}, clarity {rows[me][2]:.2f}")
print("Closest:", "  ".join(f"#{ids[i]} {similarity[i]:.2f}" for i in closest))
print("Random: ", "  ".join(f"#{ids[i]} {similarity[i]:.2f}" for i in others))

sheet = Image.new("RGB", (10 * 150, 2 * 150))
for n, i in enumerate([me, *closest, *others]):
    sheet.paste(Image.open(data / "cache" / "face" / f"{ids[i]}.jpg").resize((150, 150)), (n % 10 * 150, n // 10 * 150))
sheet.save(data / "compare.jpg")
print("Saved", data / "compare.jpg")
