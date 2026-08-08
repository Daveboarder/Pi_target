"""Insert synthetic shots so the web UI can be tested without a camera.

Usage:
    python simulate.py [--shots N] [--spread S]

It writes a default calibration if none exists, ensures there is an active
session, then adds N random hits clustered around the center. Handy for
developing the dashboard on a machine with no Pi camera attached.
"""

import argparse
import os
import random

import yaml

import calibration
import db
from scoring import Scorer

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--shots", type=int, default=10)
    parser.add_argument("--spread", type=float, default=0.35,
                        help="hit spread as a fraction of target radius")
    args = parser.parse_args()

    with open(os.path.join(BASE_DIR, "config.yaml"), encoding="utf-8") as f:
        config = yaml.safe_load(f)

    db.configure(os.path.join(BASE_DIR, config["database"]["path"]))
    scorer = Scorer(config["target"]["rings"],
                    config["target"].get("miss_points", 0))

    calib = calibration.load(config)
    if not calib:
        calib = calibration.manual(640, 360, 300, 1280, 720)
        calibration.save(config, calib)
        print("Wrote default calibration:", calib)

    users = db.list_users()
    user_id = users[0]["id"] if users else None

    session = db.get_active_session()
    if not session:
        session = db.create_session("Simulated session", user_id=user_id)
        print("Created session:", session["id"], "for user", session.get("user_name"))

    for _ in range(args.shots):
        r = abs(random.gauss(0, args.spread)) * calib["radius"]
        theta = random.uniform(0, 6.283)
        x_px = calib["cx"] + r * random.uniform(-1, 1)
        y_px = calib["cy"] + r * random.uniform(-1, 1)
        res = scorer.score_point(x_px, y_px, calib)
        db.add_shot(session["id"], x_px, y_px, res["x_norm"], res["y_norm"],
                    res["dist_norm"], res["ring"], res["points"])
        print(f"shot ring {res['ring']} = {res['points']} pts")

    print(f"Added {args.shots} shots to session {session['id']}.")


if __name__ == "__main__":
    main()
