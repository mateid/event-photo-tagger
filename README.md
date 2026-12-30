# Event photo tagger

![Illustration of a group photo with four people tagged by name and one marked “Who is this?”](docs/social-preview.png)

For weddings, parties, reunions and other events. Finds every face in a photo folder, groups the ones that look alike, and asks who they are.
Then you can find photos by one or more people. Everything runs on your own computer.

- [Using it](#using-it)
- [How it works](#how-it-works): [detect](#1-detect-where-are-the-faces) → [align](#2-align-put-every-face-in-the-same-pose) → [embed](#3-embed-turn-a-face-into-numbers) → [group](#4-group-which-faces-are-the-same-person) → [suggest](#5-suggest-learn-from-the-names-you-give)
- [What went wrong along the way](#what-went-wrong-along-the-way)
- [Try it yourself](#try-it-yourself)
- [The rest of the app](#the-rest-of-the-app)

## Using it

Needs [uv](https://docs.astral.sh/uv/) and Node.js. Open PowerShell in this folder. The first time, tell it where the photos are:

```powershell
.\run.ps1 --photos "D:\my-photos"
```

It remembers the folder, so after that just use `.\run.ps1`. It indexes any new photos, then prints the address, QR code
and PIN. Keep the window open.

**"Running scripts is disabled on this system"?** That's the Windows default. Either allow it just this once:

```powershell
powershell -ExecutionPolicy Bypass -File .\run.ps1 --photos "D:\my-photos"
```

or allow local scripts for your user account from now on:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

If you downloaded a ZIP instead of using `git clone`, and it says the script "is not digitally signed", also run
`Unblock-File .\run.ps1` once.

- **Change the PIN:** `.\run.ps1 --pin 1234` (signs out every device)
- **Skip blurry faces:** open **Blur limit** on the Label page and drag the slider. It shows real faces on both sides of the
  limit. Nothing is deleted, names you've saved stay, and moving it back brings the faces back.
- **Another event:** set `EVENT_DATA` to a new folder, so each event has its own index. `--port 9000` changes the port.
- **Your data:** `data/index.db` holds all names and tags, with daily copies in `data/backups/`.
  Photos are only ever read. `data/cache/` holds thumbnails.
- **Face models:** InsightFace `buffalo_l`, licensed for non-commercial use. They download by themselves the first time
  (about 280 MB). [Install them by hand](#installing-the-face-models-by-hand) if that fails or the computer is offline.
- **macOS and Linux:** `cd frontend && npm install && npm run build`, then `uv run python -m backend --photos ~/my-photos`.
  This should work, using the processor instead of the graphics card, but it has only been tested on Windows.

### Installing the face models by hand

1. Download [`buffalo_l.zip`](https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip) from the
   [InsightFace release page](https://github.com/deepinsight/insightface/releases/tag/v0.7).
2. Copy these two files from the ZIP into `data/models/buffalo_l/`, creating the folders if needed. The rest aren't used.

   ```
   data/models/buffalo_l/det_10g.onnx      finds the faces
   data/models/buffalo_l/w600k_r50.onnx    turns each face into numbers
   ```
3. Start the app as usual. It uses the files it finds and skips the download.

Or in PowerShell, from the project folder:

```powershell
Invoke-WebRequest https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip -OutFile buffalo_l.zip
Expand-Archive buffalo_l.zip data\models\buffalo_l
Remove-Item buffalo_l.zip
```

The app doesn't check files you add yourself. To check them, run `Get-FileHash data\models\buffalo_l\*.onnx` and compare
with the values in `backend/models.py`.

## How it works

The key idea: **no model here knows who anyone is, and nothing is trained on your photos.**
A ready-made neural network turns each face into a list of 512 numbers, and photos of the same person
get similar lists. After that, "who is this?" is mostly a matter of measuring distances.

```
photo ─► detect ─► align ─► embed ─► group ─► you name a group
         boxes     112×112  512       look-        │
                   crops    numbers   alikes       ▼
                                        ▲      suggest more faces
                                        └──────────┘
```

The first three steps run once per photo (`backend/scan.py`, `backend/faces.py`). Grouping and suggesting run again
after every answer (`backend/grouping.py`), which is cheap: grouping all 2,414 faces took under 0.1 seconds.

### 1. Detect: where are the faces?

The detector is **SCRFD** (`det_10g.onnx`), a neural network that scans the whole image in one go. It lays grids of
points over the photo, spaced 8, 16 and 32 pixels apart; fine grids catch small faces and coarse grids catch big ones.
At every point it answers three questions:

- How sure am I that there's a face here? (0 to 1; we keep 0.5 and up)
- How far is it from here to the left, top, right and bottom edges of the face?
- Where are the eyes, the nose and the corners of the mouth?

**Two sizes.** Each photo is checked at 1920 pixels, to find distant guests, and again at 640, because a face that
fills the frame can be too big for the detector at 1920.

**Removing duplicates.** Neighbouring points all report the same face. *Non-maximum suppression* keeps the most
confident box, drops others that overlap it by more than 40%, and repeats. It also merges the two sizes.
Overlap is measured as *intersection over union*: shared area ÷ combined area.

### 2. Align: put every face in the same pose

Heads are tilted, near and far. Using the five points from step 1, we work out the rotation, scale and shift that put
the eyes, nose and mouth at fixed positions in a 112×112 image, and warp the face to fit.
The next network was trained on faces lined up this way, so skipping this step hurts accuracy.

### 3. Embed: turn a face into numbers

The recognizer is **ArcFace** (`w600k_r50.onnx`), a ResNet-50 trained on a very large set of labeled faces. Its training
pushes photos of the same person together and different people apart, whatever the lighting, expression or angle.
The people in the training set don't matter to us: what it learned about *comparing* faces works on strangers too.

Its output is an **embedding**: 512 numbers, which you can picture as an arrow in 512-dimensional space.
No single number means "beard" or "blue eyes"; only the direction as a whole is useful.

We scale every arrow to length 1 and compare two faces by the angle between them, the **cosine similarity**:

```python
similarity = (a * b).sum()    # 1 = same direction, about 0 = unrelated
```

What counts as similar? Two faces in one photo are nearly always different people, which gives free test data.
Across these photos, 95% of such pairs scored below 0.22 and 99% below 0.39. So matches start to be believable around
0.4, and there is no perfect cut-off.

**Quality.** Two measurements tell us which faces to trust:

- **Arrow length before scaling.** Unclear faces tend to produce shorter arrows. Below 17 counts as low quality.
- **Clarity.** How steep are the sharpest edges in the face, compared with its overall contrast? Blur softens edges, so
  blurry faces score low. Below 0.14 counts as low quality, and the **Blur limit** slider uses the same number.
  The first version used a common blur test, the *variance of the Laplacian*. Sorting real faces by it showed that it
  mostly picked out *dark* faces, because dim images have weaker edges even in focus. Dividing by contrast fixes that.

### 4. Group: which faces are the same person?

We don't know in advance how many people there are, which rules out methods such as k-means that need to be told.
Instead we use **agglomerative clustering**:

1. Start with every face in its own group.
2. Merge the two closest groups.
3. Repeat until the closest two are too far apart.

"Distance" is 1 − similarity. Between groups we use the *average* over all pairs of faces (**average linkage**).
Using only the closest pair would let A match B and B match C until strangers are chained together.
We stop at distance 0.65, meaning an average similarity of 0.35. That can be below the 0.4 above because an average
over many pairs is steadier than any single comparison. Low-quality faces are grouped separately, with a stricter limit of 0.5.

**A useful trick:** two faces in the same photo can't be the same person, so we set their distance to the maximum, 2.
This helps keep people who look alike or are often photographed together in separate groups.

Mistakes here aren't equally bad. Splitting one person into two groups costs you one extra question; merging two people
gives wrong tags. So the settings lean towards splitting.

### 5. Suggest: learn from the names you give

Once you've named some of Anna's faces, we average their arrows into one "typical Anna" and compare every
unnamed face with it. The app asks "Is this Anna?" when:

- the similarity is at least 0.45 (0.55 for low-quality faces),
- Anna beats the second-best person by at least 0.08, so close calls aren't guessed,
- Anna isn't already tagged in that photo, and
- you haven't already said this face isn't Anna.

Each answer improves the average, so more faces can qualify next time. This is the only "learning" in the app, and no neural
network changes. Search only uses names a person confirmed, never a guess.

## What went wrong along the way

The first version of the suggestions was poor, and the fixes are probably the most useful lesson here.

To measure it, I simulated someone answering every question, with the clusters from step 4 as the answer key.

| Version | Suggested | Disagreed with the key |
|---|---|---|
| Average of the 3 best matches, threshold 0.38 | 916 | 203 (22%) |
| Compare with the person's average, threshold 0.45 | 698 | 119 (17%) |
| Same, with blurry faces handled separately | 600 | 37 (6%) |

- **Best matches favour popular people.** With 300 faces of one person, some blurry one will resemble almost anything.
- **Blurry faces resemble each other.** Their embeddings mostly describe the blur, so unrelated smudges formed "people".
  Now they never define a person, never join a clear group, and are asked about last.
- **Look at the mistakes, not just the number.** Viewing the 37 side by side, about half were *correct*: the answer key
  itself had split one person in two. The rest were blurs nobody could identify.

These were measured with the earlier blur test. The key was made by the same embeddings, so treat these as a way to compare versions, not as true accuracy.
A real accuracy figure would need photos labeled by hand.

## Try it yourself

Compare faces using your own index. This only reads from it. Run it from the project folder:

```powershell
uv run python examples/compare_faces.py        # a random clear face
uv run python examples/compare_faces.py 120    # face number 120
```

It saves `data/compare.jpg`: the chosen face first, then its closest matches, then some random faces, and prints each similarity.
Try a clear face, then a blurry one, and see how the scores change.

Then change the settings at the top of `backend/grouping.py` and restart the app:

- `CLUSTER` higher: fewer, bigger groups, with more mix-ups. Lower: more questions, but purer groups.
- `SUGGEST` higher: fewer but safer suggestions.
- `LOW_NORM` higher: more faces are treated as low quality.

Names you've already saved aren't affected.

## The rest of the app

| Part | What it does |
|---|---|
| `backend/scan.py` | Finds new, changed, moved or deleted photos, and makes thumbnails |
| `backend/faces.py` | Steps 1–3, using ONNX Runtime |
| `backend/models.py` | Downloads the face models and checks them |
| `backend/grouping.py` | Steps 4–5 |
| `backend/app.py` | Web server (FastAPI): PIN, labeling, search, undo |
| `backend/db.py` | The SQLite tables and daily backup |
| `frontend/src/` | The web page (Vue 3 and TypeScript) |

- **Running the models:** they are ONNX files, a format that isn't tied to one AI framework. ONNX Runtime runs them on
  the graphics card through DirectML. The detector took 0.025 s per image at 1920 pixels there, against 0.26 s on the
  processor. Indexing all 646 photos took a little over a minute.
- **Finding photos of several people:** each face row stores a photo and a person. For "Anna and Otto together", we select
  the faces of either and keep photos with two different people among them.
- **Two people labeling at once:** the group on your screen is reserved for two minutes at a time, renewed while it's open,
  so the other device gets different faces.
- **Photos stay untouched:** they are only opened for reading. Moved or renamed files are recognized by a fingerprint of
  their contents (SHA-1), so they keep their tags.

**Develop:** `uv run pytest`; `cd frontend`, then `npm run dev` (with the app running), or `npm run build` after UI changes.

**Read more:** [SCRFD paper](https://arxiv.org/abs/2105.04714) · [ArcFace paper](https://arxiv.org/abs/1801.07698) ·
[InsightFace](https://github.com/deepinsight/insightface) ·
[Hierarchical clustering in SciPy](https://docs.scipy.org/doc/scipy/reference/generated/scipy.cluster.hierarchy.linkage.html)

## License

The code is [MIT licensed](LICENSE). The InsightFace face models are separate: they aren't included here and are
licensed for non-commercial use only.
