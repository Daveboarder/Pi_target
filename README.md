# Pi Laser Target Scorer

Turn a Raspberry Pi + camera into a scoring system for laser dry-fire practice.
The camera watches a printed concentric-ring target; a training laser cartridge
produces a short red flash on each trigger pull. Computer vision detects the
flash, maps it to a scoring ring, stores the shot in SQLite, and a web dashboard
(served on your local network) shows hits, scores, session stats, and history.

## How it works

```
Pi Camera --> detector (red flash + brightness diff) --> scoring (ring -> points)
                                                              |
                                                          SQLite DB
                                                              |
                                            Flask web dashboard (LAN)
```

- **detector.py** grabs frames (Picamera2 or a USB webcam), isolates the
  transient red dot (HSV red mask AND brighter-than-background), debounces so
  one flash = one shot, scores it, and writes it to the database.
- **scoring.py** converts a pixel hit into a normalized distance from the
  calibrated center and maps it to the ring/point table in `config.yaml`.
- **calibration.py** stores the target center and outer radius (auto-detected
  or set by hand in the web UI).
- **app.py** is the Flask app: REST API + Live / History / Calibrate pages.

## Requirements

- Raspberry Pi (3/4/5 or Zero 2 W) with Raspberry Pi OS
- Raspberry Pi Camera Module (or a USB webcam)
- A red training laser cartridge / SIRT-style pistol that flashes on trigger
- A printed concentric-ring target

## Install (on the Raspberry Pi)

```bash
sudo apt update
sudo apt install -y python3-picamera2 python3-venv   # picamera2 for the Pi camera

git clone <your-repo> pi_laser_target        # or copy this folder to the Pi
cd pi_laser_target

python3 -m venv --system-site-packages .venv # system-site-packages exposes picamera2
source .venv/bin/activate
pip install -r requirements.txt
```

> `--system-site-packages` lets the venv see the apt-installed `picamera2`.
> For a USB webcam you can skip picamera2 and set `camera.source: usb` in
> `config.yaml`.

## Run

```bash
python app.py
```

Then open `http://<pi-ip>:8000` from any device on the same network.

### Run as a service (starts on boot)

Edit paths/user in `pi-laser-target.service`, then:

```bash
sudo cp pi-laser-target.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now pi-laser-target
journalctl -u pi-laser-target -f      # view logs
```

## First-time setup

1. Mount the camera and target so both stay fixed.
2. Open the **Manage** page and add a shooter (or use the built-in *Default*).
3. Open the **Calibrate** page and pick a mode:
   - **Simple (square-on):** click **Auto detect**, or click the target center
     then the outer ring edge. Use this when the camera faces the target
     straight on.
   - **Perspective (4-point):** click the outer ring at 4 points in order
     (top, right, bottom, left). This corrects for a tilted / off-axis camera
     via a homography so scoring stays accurate. Use this whenever the camera
     cannot be mounted square to the target.
   The camera view is a live stream, so you can position everything in place.
   Press **Save calibration**.
4. Go to **Live**, choose the shooter, name a session, and press
   **Start session**. Toggle **Show camera** for a live overlay of the rings.
5. Shoot. Hits appear on the target diagram with running score and stats.
6. **Stop session** when done; review any session on the **History** page,
   filtered by shooter.

## Multiple shooters

The **Manage** tab lets several people share one target install. Each session
is tied to a shooter, chosen when you start it on the **Live** page, and the
**History** page can be filtered per shooter. Deleting a shooter with recorded
sessions asks for confirmation before removing their sessions too.

## Configuration (`config.yaml`)

- `camera`: source (`picamera2`/`usb`), resolution, fps, rotation, exposure.
- `detection`: red HSV thresholds, blob size limits, brightness threshold, and
  `cooldown_ms` (how long to ignore new hits after one is registered).
- `target.rings`: the ring table `{outer_fraction, points}`. `outer_fraction` is
  the ring's outer edge as a fraction of the calibrated radius. Edit these to
  match any target and scoring scheme; `miss_points` is scored outside the
  outermost ring.
- `web`: host/port. `database`: DB and calibration file paths.

## Testing without a camera

You can develop the dashboard on any machine (no camera needed):

```bash
python simulate.py --shots 15     # writes a default calibration + fake shots
python app.py                     # then browse http://localhost:8000
```

## Tuning tips

- **Missed flashes:** a 30 fps camera can miss very short (<30 ms) pulses. Use a
  cartridge with a longer pulse, raise `fps`, and set `cooldown_ms` a bit below
  your fastest realistic split time.
- **False hits from lighting:** lower `camera.exposure` so only the laser
  saturates, raise the saturation/value floors in the HSV ranges, and keep other
  red light sources out of frame.
- **IR vs red trainers:** some SIRT lasers emit IR on take-up and red on the
  shot. The HSV ranges target red; adjust if your trainer differs.
- **Bumped setup:** recalibrate from the Calibrate page if the camera or target
  moves.

## Project layout

```
pi_laser_target/
  app.py              Flask app + REST API + detector startup
  detector.py         Camera capture + laser-flash detection thread
  scoring.py          Pixel -> ring -> points
  calibration.py      Detect/store target geometry (circle or 4-point perspective)
  db.py               SQLite schema + queries (users, sessions, shots)
  config.yaml         All tunable settings
  simulate.py         Insert fake shots for UI testing
  templates/          index / history / calibrate / manage pages
  static/             CSS + JS (target diagram, pages)
  data/               SQLite DB + calibration.json (created at runtime)
  pi-laser-target.service   systemd unit
```
