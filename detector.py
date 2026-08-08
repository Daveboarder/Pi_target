"""Camera capture + laser-flash detection running on a background thread.

The detector continuously grabs frames, isolates the transient red laser dot
(HSV red mask AND brightness-above-rolling-background), debounces so a single
trigger flash produces exactly one shot, scores the hit against the current
calibration, and writes it to the database for the active session.

It degrades gracefully: if no camera is available (e.g. developing on a laptop
without picamera2) the thread stays alive and the web UI keeps working -- only
live detection and snapshots are unavailable.
"""

import threading
import time

import numpy as np


class Camera:
    """Thin wrapper over Picamera2 or an OpenCV VideoCapture (USB webcam)."""

    def __init__(self, cfg):
        self.cfg = cfg or {}
        self.kind = None
        self.cap = None
        self.picam = None
        self.error = None
        self._open()

    def _open(self):
        source = str(self.cfg.get("source", "picamera2")).lower()
        width = int(self.cfg.get("width", 1280))
        height = int(self.cfg.get("height", 720))

        if source == "picamera2":
            if self._open_picamera(width, height):
                return
            # Fall through to USB if the Pi camera stack is unavailable.

        self._open_usb(width, height)

    def _open_picamera(self, width, height):
        try:
            from picamera2 import Picamera2

            self.picam = Picamera2()
            config = self.picam.create_video_configuration(
                main={"size": (width, height), "format": "RGB888"}
            )
            self.picam.configure(config)
            exposure = int(self.cfg.get("exposure", -1))
            if exposure > 0:
                self.picam.set_controls(
                    {"ExposureTime": exposure, "AeEnable": False}
                )
            self.picam.start()
            time.sleep(0.5)  # let auto-gain settle
            self.kind = "picamera2"
            return True
        except Exception as exc:  # noqa: BLE001 - report and fall back
            self.error = f"picamera2 unavailable: {exc}"
            print(f"[camera] {self.error}")
            self.picam = None
            return False

    def _open_usb(self, width, height):
        try:
            import cv2

            index = int(self.cfg.get("usb_index", 0))
            cap = cv2.VideoCapture(index)
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
            if cap.isOpened():
                self.cap = cap
                self.kind = "usb"
                return True
            cap.release()
            self.error = f"USB camera index {index} could not be opened"
        except Exception as exc:  # noqa: BLE001
            self.error = f"USB camera unavailable: {exc}"
        print(f"[camera] {self.error}")
        return False

    @property
    def available(self):
        return self.kind is not None

    def read(self):
        """Return a BGR frame (numpy array) or None."""
        if self.kind == "picamera2":
            import cv2

            frame = self.picam.capture_array()
            return cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)
        if self.kind == "usb":
            ok, frame = self.cap.read()
            return frame if ok else None
        return None

    def release(self):
        try:
            if self.kind == "picamera2" and self.picam is not None:
                self.picam.stop()
            elif self.kind == "usb" and self.cap is not None:
                self.cap.release()
        except Exception:  # noqa: BLE001
            pass


class Detector(threading.Thread):
    def __init__(self, config, db, scorer, calib):
        super().__init__(daemon=True)
        self.config = config
        self.db = db
        self.scorer = scorer
        self.calib = calib

        cam_cfg = config.get("camera", {})
        self.rotation = int(cam_cfg.get("rotation", 0)) % 360
        self.camera = Camera(cam_cfg)

        self.det = config.get("detection", {})
        self.cooldown = float(self.det.get("cooldown_ms", 500)) / 1000.0

        self._lock = threading.Lock()
        self._latest = None
        self._bg = None
        self._last_hit_ts = 0.0
        self._running = True
        self.last_detection = None  # {x_px, y_px, ts} for UI feedback

    # --- public API ---------------------------------------------------------

    @property
    def camera_available(self):
        return self.camera.available

    @property
    def camera_error(self):
        return self.camera.error

    def set_calibration(self, calib):
        with self._lock:
            self.calib = calib

    def stop(self):
        self._running = False

    def snapshot_jpeg(self, overlay=True):
        """Return the latest frame as JPEG bytes (with optional ring overlay)."""
        import cv2

        with self._lock:
            frame = None if self._latest is None else self._latest.copy()
            calib = self.calib
        if frame is None:
            return None
        if overlay and calib:
            self._draw_overlay(frame, calib)
        ok, buf = cv2.imencode(".jpg", frame)
        return buf.tobytes() if ok else None

    def latest_frame(self):
        with self._lock:
            return None if self._latest is None else self._latest.copy()

    # --- main loop ----------------------------------------------------------

    def run(self):
        if not self.camera.available:
            print("[detector] No camera available; detection disabled.")
            return
        print(f"[detector] Running on {self.camera.kind} camera.")
        while self._running:
            frame = self.camera.read()
            if frame is None:
                time.sleep(0.03)
                continue
            frame = self._rotate(frame)
            with self._lock:
                self._latest = frame
            try:
                self._process(frame)
            except Exception as exc:  # noqa: BLE001 - keep the loop alive
                print(f"[detector] processing error: {exc}")
        self.camera.release()

    def _rotate(self, frame):
        if self.rotation == 0:
            return frame
        import cv2

        codes = {
            90: cv2.ROTATE_90_CLOCKWISE,
            180: cv2.ROTATE_180,
            270: cv2.ROTATE_90_COUNTERCLOCKWISE,
        }
        return cv2.rotate(frame, codes[self.rotation])

    def _process(self, frame):
        import cv2

        cfg = self.det
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        mask = cv2.bitwise_or(
            cv2.inRange(
                hsv,
                np.array(cfg["hsv_lower_1"]),
                np.array(cfg["hsv_upper_1"]),
            ),
            cv2.inRange(
                hsv,
                np.array(cfg["hsv_lower_2"]),
                np.array(cfg["hsv_upper_2"]),
            ),
        )

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).astype("float32")
        if self._bg is None:
            self._bg = gray.copy()
        diff = cv2.absdiff(gray, self._bg)
        bright = (diff > cfg.get("brightness_diff", 40)).astype("uint8") * 255

        alpha = float(cfg.get("background_alpha", 0.1))
        self._bg = (1.0 - alpha) * self._bg + alpha * gray

        combined = cv2.bitwise_and(mask, bright)
        combined = cv2.morphologyEx(
            combined, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)
        )

        centroid = self._largest_blob(combined)
        if centroid is not None:
            self._maybe_register(*centroid)

    def _largest_blob(self, mask):
        import cv2

        cfg = self.det
        min_area = float(cfg.get("min_area", 2))
        max_area = float(cfg.get("max_area", 800))

        contours, _ = cv2.findContours(
            mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )
        best = None
        best_area = 0.0
        for c in contours:
            area = cv2.contourArea(c)
            # Tiny dots can report area ~0; use pixel count as a floor.
            if area == 0:
                area = float(len(c))
            if area < min_area or area > max_area:
                continue
            if area > best_area:
                best_area = area
                best = c
        if best is None:
            return None

        m = cv2.moments(best)
        if m["m00"] != 0:
            return m["m10"] / m["m00"], m["m01"] / m["m00"]
        x, y, w, h = cv2.boundingRect(best)
        return x + w / 2.0, y + h / 2.0

    def _maybe_register(self, cx, cy):
        now = time.time()
        if now - self._last_hit_ts < self.cooldown:
            return

        with self._lock:
            calib = self.calib
        self.last_detection = {"x_px": cx, "y_px": cy, "ts": now}

        session = self.db.get_active_session()
        if not session or not calib:
            return

        self._last_hit_ts = now
        res = self.scorer.score_point(cx, cy, calib)
        self.db.add_shot(
            session["id"],
            cx,
            cy,
            res["x_norm"],
            res["y_norm"],
            res["dist_norm"],
            res["ring"],
            res["points"],
        )
        print(
            f"[detector] shot at ({cx:.0f},{cy:.0f}) "
            f"ring {res['ring']} = {res['points']} pts"
        )

    def _draw_overlay(self, frame, calib):
        import cv2

        rings = sorted(
            self.config["target"]["rings"], key=lambda r: r["outer_fraction"]
        )

        if calib.get("mode") == "quad":
            self._draw_quad_overlay(frame, calib, rings)
            return

        cx, cy, radius = int(calib["cx"]), int(calib["cy"]), int(calib["radius"])
        for ring in rings:
            r = int(radius * ring["outer_fraction"])
            cv2.circle(frame, (cx, cy), r, (0, 255, 0), 1)
        cv2.drawMarker(
            frame, (cx, cy), (0, 255, 255), cv2.MARKER_CROSS, 20, 2
        )

    def _draw_quad_overlay(self, frame, calib, rings):
        """Draw rectified rings by mapping canonical circles back to the image."""
        import cv2

        inv = np.array(calib["inv_matrix"])
        thetas = np.linspace(0, 2 * np.pi, 48)
        for ring in rings:
            rr = ring["outer_fraction"] * 0.5
            us = 0.5 + rr * np.cos(thetas)
            vs = 0.5 + rr * np.sin(thetas)
            pts = []
            for u, v in zip(us, vs):
                w = inv @ np.array([u, v, 1.0])
                pts.append([w[0] / w[2], w[1] / w[2]])
            pts = np.array(pts, dtype=np.int32).reshape((-1, 1, 2))
            cv2.polylines(frame, [pts], True, (0, 255, 0), 1)

        # Center marker and the 4 calibration points.
        cv2.drawMarker(
            frame,
            (int(calib["cx"]), int(calib["cy"])),
            (0, 255, 255),
            cv2.MARKER_CROSS,
            20,
            2,
        )
        for p in calib.get("points", []):
            cv2.circle(frame, (int(p[0]), int(p[1])), 5, (255, 128, 0), -1)
