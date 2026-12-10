"""DocLayout-YOLO page layout detection (same model and decoding as zotero-figure)."""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pymupdf

MODEL_FILE = Path(__file__).parent / "models" / "doclayout-yolo-docstructbench-q8-6c25a56c.onnx"
MODEL_SHA256 = "6c25a56caf796a074e26def15eea9018686836155fd9e15e5e0950e9c08a4cac"
INPUT_SIZE = 640
LABELS = (
    "title", "plain_text", "abandon", "figure", "figure_caption",
    "table", "table_caption", "table_footnote", "isolate_formula", "formula_caption",
)
# zotero-figure keeps figure boxes down to 0.1; the extractor treats < 0.25 as rescue-only.
THRESHOLDS = {"figure": 0.1}
NMS_IOU = 0.45


class ModelError(RuntimeError):
    """The bundled model is missing, corrupted, or cannot be loaded."""


@dataclass(frozen=True)
class Region:
    label: str
    score: float
    rect: pymupdf.Rect


class LayoutModel:
    def __init__(self, model_path: Path = MODEL_FILE) -> None:
        if not model_path.is_file():
            raise ModelError(f"layout model not found: {model_path}")
        digest = hashlib.sha256(model_path.read_bytes()).hexdigest()
        if digest != MODEL_SHA256:
            raise ModelError(f"layout model SHA-256 mismatch: {digest}")
        try:
            import onnxruntime as ort
        except ImportError as exc:
            raise ModelError("onnxruntime is required: pip install onnxruntime") from exc
        available = set(ort.get_available_providers())
        providers = [p for p in ("CUDAExecutionProvider", "CPUExecutionProvider") if p in available]
        options = ort.SessionOptions()
        options.log_severity_level = 3
        if os.environ.get("SCI_FIGURE_THREADS"):
            options.intra_op_num_threads = int(os.environ["SCI_FIGURE_THREADS"])
        self._session = ort.InferenceSession(str(model_path), options, providers=providers)
        self._input = self._session.get_inputs()[0].name
        self.provider = self._session.get_providers()[0]

    def detect(self, page: pymupdf.Page) -> list[Region]:
        """Regions in unrotated page coordinates (points, origin top-left)."""
        scale = INPUT_SIZE / max(page.rect.width, page.rect.height)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csRGB, alpha=False)
        rows = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)
        image = rows[:, : pix.w * 3].reshape(pix.h, pix.w, 3)
        canvas = np.full((INPUT_SIZE, INPUT_SIZE, 3), 255, np.uint8)
        canvas[: pix.h, : pix.w] = image
        tensor = (canvas.astype(np.float32) / 255.0).transpose(2, 0, 1)[None]
        output = self._session.run(None, {self._input: tensor})[0][0]
        return _decode(output, scale, page)


def _decode(output: np.ndarray, scale: float, page: pymupdf.Page) -> list[Region]:
    scores = output[4:]
    class_ids = scores.argmax(axis=0)
    best = scores.max(axis=0)
    regions: list[Region] = []
    for class_id, label in enumerate(LABELS):
        threshold = THRESHOLDS.get(label)
        if threshold is None:
            continue
        idx = np.where((class_ids == class_id) & (best > threshold))[0]
        if idx.size == 0:
            continue
        cx, cy, w, h = output[:4, idx]
        boxes = np.stack([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], axis=1)
        for i in _nms(boxes, best[idx], NMS_IOU):
            regions.append(Region(label, float(best[idx][i]), _to_page(boxes[i], scale, page)))
    return regions


def _to_page(box: np.ndarray, scale: float, page: pymupdf.Page) -> pymupdf.Rect:
    # Same space as page.rect, which is what get_pixmap(clip=) and get_text(clip=) expect.
    return pymupdf.Rect(*(float(v) / scale for v in box)) & page.rect


def _nms(boxes: np.ndarray, scores: np.ndarray, iou_threshold: float) -> list[int]:
    order = np.argsort(-scores)
    area = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
    keep: list[int] = []
    while order.size:
        i = int(order[0])
        keep.append(i)
        rest = order[1:]
        x0 = np.maximum(boxes[i, 0], boxes[rest, 0])
        y0 = np.maximum(boxes[i, 1], boxes[rest, 1])
        x1 = np.minimum(boxes[i, 2], boxes[rest, 2])
        y1 = np.minimum(boxes[i, 3], boxes[rest, 3])
        inter = np.clip(x1 - x0, 0, None) * np.clip(y1 - y0, 0, None)
        iou = inter / (area[i] + area[rest] - inter + 1e-6)
        order = rest[iou <= iou_threshold]
    return keep
