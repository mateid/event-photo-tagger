"""Face detection (SCRFD) and embedding (ArcFace) directly on ONNX Runtime."""
import cv2
import numpy as np
import onnxruntime as ort

from . import config

ARC_POINTS = np.array(
    [[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366], [41.5493, 92.3655], [70.7299, 92.2041]],
    dtype=np.float32)


def _session(name: str, size: int | None = None) -> ort.InferenceSession:
    opts = ort.SessionOptions()
    opts.log_severity_level = 3
    if size:  # DirectML rejects this model at large sizes unless the input shape is fixed
        opts.add_free_dimension_override_by_name("?", size)
    wanted = ["DmlExecutionProvider", "CPUExecutionProvider"]
    providers = [p for p in wanted if p in ort.get_available_providers()]
    if "DmlExecutionProvider" in providers:
        opts.enable_mem_pattern = False
        opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    return ort.InferenceSession(str(config.MODELS / name), opts, providers=providers)


def nms(boxes: np.ndarray, scores: np.ndarray, thresh: float = 0.4) -> list[int]:
    area = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
    order, keep = scores.argsort()[::-1], []
    while order.size:
        i, rest = order[0], order[1:]
        keep.append(int(i))
        lt = np.maximum(boxes[i, :2], boxes[rest, :2])
        rb = np.minimum(boxes[i, 2:], boxes[rest, 2:])
        inter = np.prod(np.clip(rb - lt, 0, None), axis=1)
        order = rest[inter / (area[i] + area[rest] - inter) <= thresh]
    return keep


class FaceEngine:
    # The big pass finds distant guests, the small one catches frame-filling close-ups.
    SIZES = (1920, 640)

    def __init__(self):
        self.det = {s: _session("det_10g.onnx", s) for s in self.SIZES}
        self.rec = _session("w600k_r50.onnx")

    def _detect_at(self, img: np.ndarray, size: int, thresh: float):
        scale = size / max(img.shape[:2])
        small = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)[:size, :size]
        canvas = np.zeros((size, size, 3), np.float32)
        canvas[: small.shape[0], : small.shape[1]] = small
        blob = ((canvas - 127.5) / 128).transpose(2, 0, 1)[None]
        out = self.det[size].run(None, {self.det[size].get_inputs()[0].name: blob})
        found = []
        for i, stride in enumerate((8, 16, 32)):
            scores = out[i].ravel()
            n = size // stride
            centers = np.stack(np.mgrid[:n, :n][::-1], axis=-1).reshape(-1, 2) * stride
            centers = np.repeat(centers, 2, axis=0).astype(np.float32)
            m = scores >= thresh
            c, d, k = centers[m], out[i + 3][m] * stride, out[i + 6][m] * stride
            boxes = np.hstack([c - d[:, :2], c + d[:, 2:]])
            points = k.reshape(-1, 5, 2) + c[:, None]
            found.append((boxes / scale, scores[m], points / scale))
        return [np.concatenate(p) for p in zip(*found)]

    def analyze(self, img: np.ndarray, thresh: float = 0.5) -> list[dict]:
        """img is full-resolution RGB. Returns pixel boxes with unit embeddings."""
        boxes, scores, points = (
            np.concatenate(p) for p in zip(*(self._detect_at(img, s, thresh) for s in self.SIZES)))
        if not len(boxes):
            return []
        keep = nms(boxes, scores)
        crops = []
        for i in keep:
            m, _ = cv2.estimateAffinePartial2D(points[i].astype(np.float32), ARC_POINTS, method=cv2.LMEDS)
            if m is None:
                m = np.float32([[1, 0, 0], [0, 1, 0]])
            # Shrink first when the face is much larger than 112px, to avoid aliasing.
            f = min(1.0, 2 * float(np.hypot(m[0, 0], m[1, 0])))
            x0, y0 = np.maximum(boxes[i, :2] - (boxes[i, 2:] - boxes[i, :2]) * 0.6, 0).astype(int)
            x1, y1 = (boxes[i, 2:] + (boxes[i, 2:] - boxes[i, :2]) * 0.6).astype(int)
            patch = img[y0:y1, x0:x1]
            patch = cv2.resize(patch, None, fx=f, fy=f, interpolation=cv2.INTER_AREA) if f < 1 else patch
            m = m.copy()
            m[:, 2] += m[:, :2] @ np.array([x0, y0], float)
            m[:, :2] /= f
            crops.append(cv2.warpAffine(patch, m, (112, 112)))
        blob = ((np.stack(crops).astype(np.float32) - 127.5) / 127.5).transpose(0, 3, 1, 2)
        name = self.rec.get_inputs()[0].name
        emb = np.concatenate([self.rec.run(None, {name: blob[i : i + 1]})[0] for i in range(len(blob))])
        norms = np.linalg.norm(emb, axis=1)
        return [dict(box=boxes[i], score=float(scores[i]), norm=float(n), embedding=(e / n).astype(np.float32))
                for i, e, n in zip(keep, emb, norms)]
