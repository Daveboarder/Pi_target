"""Map a detected hit position to a scoring ring and point value.

The scorer is driven entirely by the ring table in ``config.yaml`` so any
concentric-ring target can be described without code changes.
"""

import math


class Scorer:
    def __init__(self, rings, miss_points=0):
        # Sort innermost first so the first match is the highest-scoring ring.
        self.rings = sorted(rings, key=lambda r: r["outer_fraction"])
        self.miss_points = miss_points

    def score_norm(self, dist_norm):
        """Return (ring_number, points) for a normalized distance from center.

        ring_number counts from the center outwards (1 = bullseye). 0 means the
        hit fell outside the outermost ring (a miss).
        """
        for idx, ring in enumerate(self.rings):
            if dist_norm <= ring["outer_fraction"]:
                ring_number = len(self.rings) - idx
                return ring_number, ring["points"]
        return 0, self.miss_points

    def score_point(self, x_px, y_px, calib):
        """Score a pixel coordinate against a calibration.

        Supports two calibration modes:
          - "circle": simple center + radius, assumes the camera is square-on.
          - "quad":   a homography that rectifies a tilted/off-axis view so the
                      target is corrected for perspective before scoring.
        """
        x_norm, y_norm = normalize_point(x_px, y_px, calib)
        dist_norm = math.hypot(x_norm, y_norm)

        ring, points = self.score_norm(dist_norm)
        return {
            "x_norm": x_norm,
            "y_norm": y_norm,
            "dist_norm": dist_norm,
            "ring": ring,
            "points": points,
        }


def normalize_point(x_px, y_px, calib):
    """Convert an image pixel to normalized target coordinates.

    Returns (x_norm, y_norm) where the center is (0, 0) and the outer ring sits
    at distance 1.0. y grows downward, matching image space.
    """
    if calib.get("mode") == "quad":
        m = calib["matrix"]
        denom = m[2][0] * x_px + m[2][1] * y_px + m[2][2]
        if denom == 0:
            return 0.0, 0.0
        u = (m[0][0] * x_px + m[0][1] * y_px + m[0][2]) / denom
        v = (m[1][0] * x_px + m[1][1] * y_px + m[1][2]) / denom
        # Unit square centered at (0.5, 0.5), radius 0.5.
        return (u - 0.5) / 0.5, (v - 0.5) / 0.5

    radius = calib.get("radius") or 1.0
    return (x_px - calib["cx"]) / radius, (y_px - calib["cy"]) / radius
