"""Flask web app + REST API for the Pi Laser Target Scorer.

Serves the dashboard/history/calibration pages and a small JSON API. On start
it initialises the database and launches the background camera detector thread.
"""

import json
import math
import os
import time

import yaml
from flask import (
    Flask,
    Response,
    jsonify,
    render_template,
    request,
    stream_with_context,
)

import calibration
import db
from detector import Detector
from scoring import Scorer

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def load_config():
    path = os.path.join(BASE_DIR, "config.yaml")
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


config = load_config()
db.configure(os.path.join(BASE_DIR, config["database"]["path"]))

scorer = Scorer(
    config["target"]["rings"],
    miss_points=config["target"].get("miss_points", 0),
)
_calib = calibration.load(config)
detector = Detector(config, db, scorer, _calib)
detector.start()

app = Flask(__name__)


# --- helpers ----------------------------------------------------------------

def compute_stats(shots):
    """Aggregate a list of shot dicts into session-level statistics."""
    count = len(shots)
    if count == 0:
        return {
            "count": 0,
            "total": 0,
            "average": 0,
            "best": 0,
            "group_size_norm": 0,
            "mpi": None,
        }

    total = sum(s["points"] for s in shots)
    best = max(s["points"] for s in shots)
    mean_x = sum(s["x_norm"] for s in shots) / count
    mean_y = sum(s["y_norm"] for s in shots) / count

    # Group size = largest distance between any two hits (normalized units).
    group = 0.0
    for i in range(count):
        for j in range(i + 1, count):
            d = math.hypot(
                shots[i]["x_norm"] - shots[j]["x_norm"],
                shots[i]["y_norm"] - shots[j]["y_norm"],
            )
            group = max(group, d)

    return {
        "count": count,
        "total": total,
        "average": round(total / count, 2),
        "best": best,
        "group_size_norm": round(group, 3),
        "mpi": {"x": round(mean_x, 3), "y": round(mean_y, 3)},
    }


def session_payload(session):
    shots = db.get_shots(session["id"])
    return {
        "session": session,
        "shots": shots,
        "stats": compute_stats(shots),
    }


# --- pages ------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/history")
def history_page():
    return render_template("history.html")


@app.route("/calibrate")
def calibrate_page():
    return render_template("calibrate.html")


@app.route("/manage")
def manage_page():
    return render_template("manage.html")


# --- API: users -------------------------------------------------------------

@app.route("/api/users", methods=["GET"])
def api_users():
    return jsonify({"users": db.list_users()})


@app.route("/api/users", methods=["POST"])
def api_users_create():
    data = request.get_json(force=True, silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "Name is required"}), 400
    try:
        user = db.create_user(name)
    except Exception:  # noqa: BLE001 - typically a UNIQUE clash
        return jsonify({"error": "A user with that name already exists"}), 409
    return jsonify({"user": user})


@app.route("/api/users/<int:user_id>", methods=["PATCH"])
def api_users_rename(user_id):
    data = request.get_json(force=True, silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "Name is required"}), 400
    db.rename_user(user_id, name)
    return jsonify({"user": db.get_user(user_id)})


@app.route("/api/users/<int:user_id>", methods=["DELETE"])
def api_users_delete(user_id):
    cascade = request.args.get("cascade", "0") == "1"
    count = db.user_session_count(user_id)
    if count and not cascade:
        return (
            jsonify({"error": "user_has_sessions", "session_count": count}),
            409,
        )
    db.delete_user(user_id, cascade=cascade)
    return jsonify({"ok": True})


# --- API: config & calibration ---------------------------------------------

@app.route("/api/config")
def api_config():
    return jsonify(
        {
            "rings": sorted(
                config["target"]["rings"], key=lambda r: r["outer_fraction"]
            ),
            "miss_points": config["target"].get("miss_points", 0),
            "calibration": detector.calib,
            "camera_available": detector.camera_available,
            "camera_error": detector.camera_error,
        }
    )


@app.route("/api/calibration", methods=["GET"])
def api_get_calibration():
    return jsonify({"calibration": detector.calib})


@app.route("/api/calibrate/auto", methods=["POST"])
def api_calibrate_auto():
    frame = detector.latest_frame()
    if frame is None:
        return jsonify({"error": "No camera frame available"}), 503
    calib = calibration.auto_detect(frame)
    if calib is None:
        return jsonify({"error": "No target circle detected"}), 422
    calibration.save(config, calib)
    detector.set_calibration(calib)
    return jsonify({"calibration": calib})


@app.route("/api/calibrate/manual", methods=["POST"])
def api_calibrate_manual():
    data = request.get_json(force=True, silent=True) or {}
    try:
        calib = calibration.manual(
            data["cx"],
            data["cy"],
            data["radius"],
            data.get("width"),
            data.get("height"),
        )
    except (KeyError, TypeError, ValueError):
        return jsonify({"error": "cx, cy and radius are required"}), 400
    calibration.save(config, calib)
    detector.set_calibration(calib)
    return jsonify({"calibration": calib})


@app.route("/api/calibrate/perspective", methods=["POST"])
def api_calibrate_perspective():
    data = request.get_json(force=True, silent=True) or {}
    points = data.get("points")
    if not points or len(points) != 4:
        return jsonify(
            {"error": "Exactly 4 points required (top, right, bottom, left)"}
        ), 400
    try:
        calib = calibration.perspective(
            points, data.get("width"), data.get("height")
        )
    except (ValueError, TypeError) as exc:
        return jsonify({"error": str(exc)}), 400
    calibration.save(config, calib)
    detector.set_calibration(calib)
    return jsonify({"calibration": calib})


@app.route("/api/snapshot.jpg")
def api_snapshot():
    overlay = request.args.get("overlay", "1") != "0"
    jpeg = detector.snapshot_jpeg(overlay=overlay)
    if jpeg is None:
        return jsonify({"error": "No camera frame available"}), 503
    return Response(jpeg, mimetype="image/jpeg")


@app.route("/api/stream.mjpg")
def api_stream():
    """MJPEG live view. overlay=1 draws the calibrated rings on the feed."""
    overlay = request.args.get("overlay", "1") != "0"
    if not detector.camera_available:
        return jsonify({"error": "No camera available"}), 503

    boundary = b"--frame"

    def generate():
        while True:
            jpeg = detector.snapshot_jpeg(overlay=overlay)
            if jpeg is not None:
                yield (
                    boundary
                    + b"\r\nContent-Type: image/jpeg\r\nContent-Length: "
                    + str(len(jpeg)).encode()
                    + b"\r\n\r\n"
                    + jpeg
                    + b"\r\n"
                )
            time.sleep(0.05)

    return Response(
        stream_with_context(generate()),
        mimetype="multipart/x-mixed-replace; boundary=frame",
    )


# --- API: sessions ----------------------------------------------------------

@app.route("/api/session/start", methods=["POST"])
def api_session_start():
    data = request.get_json(force=True, silent=True) or {}
    name = (data.get("name") or "").strip() or "Session"
    user_id = data.get("user_id")
    try:
        user_id = int(user_id) if user_id not in (None, "") else None
    except (TypeError, ValueError):
        user_id = None
    profile = json.dumps(config["target"]["rings"])
    session = db.create_session(name, user_id=user_id, profile=profile)
    return jsonify(session_payload(session))


@app.route("/api/session/stop", methods=["POST"])
def api_session_stop():
    db.end_session()
    return jsonify({"ok": True})


@app.route("/api/session/current")
def api_session_current():
    session = db.get_active_session()
    if not session:
        return jsonify({"session": None, "shots": [], "stats": compute_stats([])})
    return jsonify(session_payload(session))


@app.route("/api/session/current/undo", methods=["POST"])
def api_session_undo():
    session = db.get_active_session()
    if not session:
        return jsonify({"error": "No active session"}), 400
    db.delete_last_shot(session["id"])
    return jsonify(session_payload(session))


@app.route("/api/sessions")
def api_sessions():
    user_id = request.args.get("user_id")
    try:
        user_id = int(user_id) if user_id not in (None, "") else None
    except (TypeError, ValueError):
        user_id = None
    return jsonify({"sessions": db.list_sessions(user_id=user_id)})


@app.route("/api/session/<int:session_id>")
def api_session(session_id):
    session = db.get_session(session_id)
    if not session:
        return jsonify({"error": "Not found"}), 404
    return jsonify(session_payload(session))


@app.route("/api/session/<int:session_id>", methods=["DELETE"])
def api_session_delete(session_id):
    db.delete_session(session_id)
    return jsonify({"ok": True})


if __name__ == "__main__":
    web = config.get("web", {})
    app.run(
        host=web.get("host", "0.0.0.0"),
        port=int(web.get("port", 8000)),
        threaded=True,
    )
