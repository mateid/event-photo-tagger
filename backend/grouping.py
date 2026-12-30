"""Decides which faces to ask about next: suggestions for known people, then look-alike groups."""
import numpy as np
from scipy.cluster.hierarchy import fcluster, linkage
from scipy.spatial.distance import squareform

SUGGEST = 0.45       # min similarity to the average of a person's confirmed faces
MARGIN = 0.08        # must beat the runner-up person by this much
CLUSTER = 0.65       # average-linkage cosine distance cut
MAX_GROUP = 60
# Blurry or half-hidden faces resemble each other more than their owners, so they never define
# a person or join a clear group, and need stronger evidence to be suggested.
LOW_NORM, LOW_CLARITY = 17.0, 0.14
SUGGEST_LOW, CLUSTER_LOW = 0.55, 0.5


class Grouper:
    def __init__(self, con):
        rows = con.execute("SELECT f.id, photo_id, norm, clarity, embedding FROM faces f"
                           " WHERE embedding IS NOT NULL ORDER BY f.id").fetchall()
        self.ids = np.array([r["id"] for r in rows], int)
        self.index = {int(i): k for k, i in enumerate(self.ids)}
        self.photo = np.array([r["photo_id"] for r in rows], int)
        self.norm = np.array([r["norm"] for r in rows], float)
        self.low = np.array([r["norm"] < LOW_NORM or (r["clarity"] or 0) < LOW_CLARITY for r in rows], bool)
        emb = np.stack([np.frombuffer(r["embedding"], np.float32) for r in rows]) if rows else np.zeros((0, 512), "f4")
        self.sim = emb @ emb.T

    def groups(self, con, exclude: set[int] = frozenset(), blur: float = 0) -> list[dict]:
        """All pending groups, in the order they should be asked."""
        new = np.array([self.index[r[0]] for r in con.execute(
            "SELECT f.id FROM faces f JOIN photos p ON p.id=f.photo_id"
            " WHERE f.status='new' AND p.missing=0 AND embedding IS NOT NULL"
            " AND COALESCE(clarity, 1)>=?", (blur,))
            if r[0] in self.index and r[0] not in exclude], int)
        if not len(new):
            return []
        suggestions, rest = self._suggest(con, new)
        low = self.low[rest]
        return suggestions + self._cluster(rest[~low], CLUSTER) + self._cluster(rest[low], CLUSTER_LOW)

    def _suggest(self, con, new):
        named: dict[int, list[int]] = {}
        in_photo: dict[int, set[int]] = {}
        for fid, pid, photo in con.execute("SELECT id, person_id, photo_id FROM faces WHERE status='named'"):
            in_photo.setdefault(pid, set()).add(photo)
            if fid in self.index and not self.low[self.index[fid]]:
                named.setdefault(pid, []).append(self.index[fid])
        if not named:
            return [], new
        people = list(named)
        column = {p: j for j, p in enumerate(people)}
        score = np.zeros((len(new), len(people)))
        for j, p in enumerate(people):
            s = self.sim[np.ix_(new, named[p])]
            # Cosine to the person's average face. Nearest-match scoring is unreliable for people
            # with hundreds of faces: some blurry one always happens to look similar.
            own = self.sim[np.ix_(named[p], named[p])].mean()
            score[:, j] = s.mean(axis=1) / np.sqrt(max(own, 1e-6))
            # Someone already tagged in a photo isn't a second face in it.
            score[np.isin(self.photo[new], list(in_photo[p])), j] = -1
        row = {int(self.ids[k]): i for i, k in enumerate(new)}
        for fid, pid in con.execute("SELECT face_id, person_id FROM rejections"):
            if fid in row and pid in column:
                score[row[fid], column[pid]] = -1
        best = score.argmax(axis=1)
        top = score[np.arange(len(new)), best]
        ranked = np.sort(score, axis=1)
        second = ranked[:, -2] if len(people) > 1 else np.full(len(new), -1.0)
        ok = (top >= np.where(self.low[new], SUGGEST_LOW, SUGGEST)) & (top - second >= MARGIN)
        out, used = [], np.zeros(len(new), bool)
        for j, p in enumerate(people):
            seen: set[int] = set()
            members = []
            for i in sorted(np.where(ok & (best == j))[0], key=lambda i: -top[i]):
                if self.photo[new[i]] not in seen:
                    seen.add(self.photo[new[i]])
                    members.append(i)
            used[members] = True
            for at in range(0, len(members), MAX_GROUP):
                part = members[at : at + MAX_GROUP]
                out.append(self._group("suggest", new[part], person_id=p))
        out.sort(key=lambda g: -len(g["face_ids"]))
        return out, new[~used]

    def _cluster(self, idx, cut):
        if not len(idx):
            return []
        if len(idx) == 1:
            labels = np.array([1])
        else:
            dist = 1 - self.sim[np.ix_(idx, idx)]
            dist[self.photo[idx][:, None] == self.photo[idx][None]] = 2  # same photo = different people
            np.fill_diagonal(dist, 0)
            dist = np.clip((dist + dist.T) / 2, 0, 2)
            labels = fcluster(linkage(squareform(dist, checks=False), "average"), cut, "distance")
        out = []
        for label in np.unique(labels):
            m = idx[labels == label]
            m = m[np.argsort(-self.sim[np.ix_(m, m)].mean(axis=1))]
            out.append((-len(m), -float(self.norm[m].max()), self._group("cluster", m[:MAX_GROUP])))
        out.sort(key=lambda t: t[:2])
        return [t[2] for t in out]

    def _group(self, kind, idx, person_id=None):
        return dict(kind=kind, person_id=person_id, face_ids=[int(i) for i in self.ids[idx]],
                    low=bool(self.low[idx].all()))
