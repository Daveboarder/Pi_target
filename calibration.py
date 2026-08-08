"""Target calibration: locate and persist the target center and outer radius.

Calibration maps image pixels to the scoring geometry. It can be auto-detected
from a still frame (Hough circle on the outer ring) or set manually from the
web UI. The result is stored as JSON so it survives restarts.
"""

import json
import os

_DEFAULT_PATH = "data/calibration.json"


def _path(config):
    return (config.get("database", {}) or {}).get(
        "calibration_path", _DEFAULT_PATH
    )


def load(config):
    path = _path(config)
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return None
    return None


def save(config, calib):
    path = _path(config)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(calib, f, indent=2)
    return calib


def auto_detect(frame):
    """Detect the largest circle in a BGR frame; return a calib dict or None."""
    import cv2
    import numpy as np

    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    gray = cv2.medianBlur(gray, 5)
    h, w = gray.shape
    min_dim = min(h, w)

    circles = cv2.HoughCircles(
        gray,
        cv2.HOUGH_GRADIENT,
        dp=1.2,
        minDist=min_dim,  # we only expect one target -> keep a single circle
        param1=100,
        param2=50,
        minRadius=int(min_dim * 0.15),
        maxRadius=int(min_dim * 0.50),
    )
    if circles is None:
        return None

    circles = np.round(circles[0, :]).astype(float)
    cx, cy, radius = max(circles, key=lambda c: c[2])
    return {
        "mode": "circle",
        "cx": float(cx),
        "cy": float(cy),
        "radius": float(radius),
        "width": int(w),
        "height": int(h),
    }


def manual(cx, cy, radius, width=None, height=None):
    calib = {
        "mode": "circle",
        "cx": float(cx),
        "cy": float(cy),
        "radius": float(radius),
    }
    if width is not None:
        calib["width"] = int(width)
    if height is not None:
        calib["height"] = int(height)
    return calib


# Canonical destination points for the 4 calibration clicks, in normalized
# target space (unit square). The user clicks the outer ring at:
#   top, right, bottom, left  ->  N, E, S, W of the unit circle.
_QUAD_DST = [(0.5, 0.0), (1.0, 0.5), (0.5, 1.0), (0.0, 0.5)]


def perspective(points, width=None, height=None):
    """Build a perspective calibration from 4 image points [T, R, B, L].

    Computes a homography that rectifies the (possibly tilted) target so the
    center maps to (0.5, 0.5) and the outer ring to radius 0.5 in normalized
    space. Stores both the forward (image->norm) and inverse matrices.
    """
    import cv2
    import numpy as np

    if not points or len(points) != 4:
        raise ValueError("Exactly 4 points are required (top, right, bottom, left)")

    src = np.array([[float(p[0]), float(p[1])] for p in points], dtype="float32")
    dst = np.array(_QUAD_DST, dtype="float32")

    matrix = cv2.getPerspectiveTransform(src, dst)
    inv = np.linalg.inv(matrix)

    # Center in image space (for overlay markers) = inverse-map of (0.5, 0.5).
    cvec = inv @ np.array([0.5, 0.5, 1.0])
    cx, cy = cvec[0] / cvec[2], cvec[1] / cvec[2]

    calib = {
        "mode": "quad",
        "points": [[float(p[0]), float(p[1])] for p in points],
        "matrix": matrix.tolist(),
        "inv_matrix": inv.tolist(),
        "cx": float(cx),
        "cy": float(cy),
    }
    if width is not None:
        calib["width"] = int(width)
    if height is not None:
        calib["height"] = int(height)
    return calib
