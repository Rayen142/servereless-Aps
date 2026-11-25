"""Engine Ekstraksi Embedding Wajah Deep Learning Berbasis OpenCV YuNet + SFace.

Menggunakan dua model ONNX resmi dari OpenCV Model Zoo:
- Deteksi & alignment 5-titik landmark: YuNet (`face_detection_yunet_2023mar.onnx`)
- Ekstraksi vektor embedding 128-D L2-normalized: SFace (`face_recognition_sface_2021dec.onnx`, IEEE TIFS 2021)

Referensi Model Resmi:
  https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet
  https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface

Skor kemiripan kosinus ([-1, 1]) dikalibrasi ke skala persentase [0, 100] menggunakan
Platt / Logistic Calibration agar kompatibel dengan ambang batas Amazon Rekognition
(default `FaceMatchThreshold = 80.0%`).
"""

from __future__ import annotations

import logging
import math
import threading
import urllib.request
from pathlib import Path
from typing import Any

import cv2
import numpy as np

logger = logging.getLogger("simrs.sface_engine")

APP_DIR = Path(__file__).resolve().parent
BACKEND_DIR = APP_DIR.parent
MODELS_DIR = BACKEND_DIR / "models"

YUNET_FILENAME = "face_detection_yunet_2023mar.onnx"
SFACE_FILENAME = "face_recognition_sface_2021dec.onnx"

MODEL_URLS = {
    YUNET_FILENAME: (
        "https://github.com/opencv/opencv_zoo/raw/main/models/"
        "face_detection_yunet/face_detection_yunet_2023mar.onnx"
    ),
    SFACE_FILENAME: (
        "https://github.com/opencv/opencv_zoo/raw/main/models/"
        "face_recognition_sface/face_recognition_sface_2021dec.onnx"
    ),
}

# Parameter kalibrasi logistik (Platt scaling) dari Cosine SFace -> Persentase [0..100]
# cos = 0.00 ->  9.6% | cos = 0.35 (median impostor) -> 63.6%
# cos = 0.448 (max impostor) -> 79.3% | cos = 0.50 -> 85.3% | cos = 0.90 -> 99.3%
CALIB_SLOPE = 8.0
CALIB_MIDPOINT = 0.28

_LOCK = threading.RLock()
_DETECTOR: Any = None
_RECOGNIZER: Any = None
_INIT_ATTEMPTED = False
_FILE_EMBEDDING_CACHE: dict[str, tuple[int, np.ndarray]] = {}


def _ensure_model_file(filename: str) -> Path | None:
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    dest = MODELS_DIR / filename
    if dest.exists() and dest.stat().st_size > 100_000:
        return dest
    url = MODEL_URLS[filename]
    tmp = dest.with_suffix(".onnx.part")
    try:
        logger.info("Mengunduh model OpenCV Zoo resmi: %s ...", filename)
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=180) as resp, open(tmp, "wb") as out:
            while True:
                buf = resp.read(256 * 1024)
                if not buf:
                    break
                out.write(buf)
        tmp.replace(dest)
        return dest
    except Exception as err:
        logger.warning("Gagal mengunduh model %s: %s", filename, err)
        tmp.unlink(missing_ok=True)
        return None


def is_available() -> bool:
    """Memastikan YuNet & SFace berhasil dimuat (lazy singleton)."""
    global _DETECTOR, _RECOGNIZER, _INIT_ATTEMPTED
    with _LOCK:
        if _DETECTOR is not None and _RECOGNIZER is not None:
            return True
        if _INIT_ATTEMPTED:
            return False
        _INIT_ATTEMPTED = True

        if not (hasattr(cv2, "FaceDetectorYN") and hasattr(cv2, "FaceRecognizerSF")):
            logger.warning("Versi OpenCV tidak mendukung FaceDetectorYN / FaceRecognizerSF.")
            return False

        yunet_path = _ensure_model_file(YUNET_FILENAME)
        sface_path = _ensure_model_file(SFACE_FILENAME)
        if not yunet_path or not sface_path:
            return False

        try:
            _DETECTOR = cv2.FaceDetectorYN.create(
                str(yunet_path), "", (640, 480), 0.5, 0.3, 5000
            )
            _RECOGNIZER = cv2.FaceRecognizerSF.create(str(sface_path), "")
            logger.info("OpenCV YuNet + SFace 128-D Deep Face Engine aktif.")
            return True
        except Exception as err:
            logger.warning("Gagal inisialisasi YuNet/SFace: %s", err)
            _DETECTOR = None
            _RECOGNIZER = None
            return False


def cosine_to_percentage(cos_sim: float) -> float:
    """Memetakan cosine similarity SFace ke skor persentase [0.00 .. 100.00]."""
    z = max(-40.0, min(40.0, CALIB_SLOPE * (float(cos_sim) - CALIB_MIDPOINT)))
    prob = 100.0 / (1.0 + math.exp(-z))
    return round(max(0.0, min(100.0, prob)), 2)


def extract_embedding_from_bgr(img_bgr: np.ndarray) -> np.ndarray | None:
    """Mendeteksi wajah (YuNet), menyelaraskan 5 landmark, dan mengekstrak vektor 128-D L2."""
    if img_bgr is None or img_bgr.size == 0 or not is_available():
        return None

    with _LOCK:
        h, w = img_bgr.shape[:2]
        _DETECTOR.setInputSize((w, h))
        _, faces = _DETECTOR.detect(img_bgr)
        target_img = img_bgr

        if faces is None or len(faces) == 0:
            # Coba pencerahan adaptif untuk foto studio ruang redup (low-light)
            boosted = cv2.convertScaleAbs(img_bgr, alpha=2.2, beta=25)
            _, faces = _DETECTOR.detect(boosted)
            if faces is None or len(faces) == 0:
                return None
            target_img = boosted

        best_face = max(faces, key=lambda f: float(f[2]) * float(f[3]))
        aligned = _RECOGNIZER.alignCrop(target_img, best_face)
        feat = _RECOGNIZER.feature(aligned).ravel().astype(np.float32)
        norm = float(np.linalg.norm(feat))
        if norm <= 1e-8:
            return None
        return feat / norm


def extract_embedding_from_bytes(img_bytes: bytes) -> np.ndarray | None:
    arr = np.frombuffer(img_bytes, np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        return None
    return extract_embedding_from_bgr(img)


def get_cached_file_embedding(fpath: Path) -> np.ndarray | None:
    """Cache in-memory vektor 128-D berdasarkan path & mtime_ns file gambar."""
    key = str(fpath)
    try:
        mtime_ns = fpath.stat().st_mtime_ns
    except OSError:
        return None

    cached = _FILE_EMBEDDING_CACHE.get(key)
    if cached is not None and cached[0] == mtime_ns:
        return cached[1]

    try:
        raw = fpath.read_bytes()
    except OSError:
        return None

    emb = extract_embedding_from_bytes(raw)
    if emb is not None:
        _FILE_EMBEDDING_CACHE[key] = (mtime_ns, emb)
    return emb


def compute_similarity_bytes(img_a: bytes, img_b: bytes) -> float:
    va = extract_embedding_from_bytes(img_a)
    vb = extract_embedding_from_bytes(img_b)
    if va is None or vb is None:
        return 0.0
    return cosine_to_percentage(float(np.dot(va, vb)))
