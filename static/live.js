// Live session page: start/stop sessions and poll for new hits.

let rings = [];
let cameraChecked = false;
let cameraAvailable = false;

const el = (id) => document.getElementById(id);

async function loadConfig() {
    const res = await fetch("/api/config");
    const cfg = await res.json();
    rings = cfg.rings || [];
    cameraAvailable = cfg.camera_available;
    if (!cameraChecked) {
        cameraChecked = true;
        const warn = el("camera-warning");
        if (!cfg.camera_available) {
            warn.textContent =
                "Camera not available: " + (cfg.camera_error || "unknown") +
                ". Detection is disabled until a camera is connected.";
            warn.classList.remove("hidden");
            el("camera-toggle").classList.add("hidden");
        } else if (!cfg.calibration) {
            warn.textContent =
                "No calibration found. Open the Calibrate page before shooting.";
            warn.classList.remove("hidden");
        }
    }
}

async function loadUsers() {
    const res = await fetch("/api/users");
    const { users } = await res.json();
    const sel = el("session-user");
    sel.innerHTML = "";
    users.forEach((u) => {
        const opt = document.createElement("option");
        opt.value = u.id;
        opt.textContent = u.name;
        sel.appendChild(opt);
    });
}

function toggleCamera() {
    const feed = el("camera-feed");
    const btn = el("camera-toggle");
    if (feed.classList.contains("hidden")) {
        feed.src = "/api/stream.mjpg?overlay=1";
        feed.classList.remove("hidden");
        btn.textContent = "Hide camera";
    } else {
        feed.classList.add("hidden");
        feed.src = "";
        btn.textContent = "Show camera";
    }
}

function render(data) {
    const canvas = el("target");
    const noSession = el("no-session");
    const active = el("active-session");

    if (!data.session) {
        noSession.classList.remove("hidden");
        active.classList.add("hidden");
        window.TargetDraw.draw(canvas, rings, [], {});
        el("shot-list").innerHTML = "";
        return;
    }

    noSession.classList.add("hidden");
    active.classList.remove("hidden");

    el("session-title").textContent = data.session.name;
    el("session-user-label").textContent =
        "Shooter: " + (data.session.user_name || "-");
    const s = data.stats;
    el("stat-count").textContent = s.count;
    el("stat-total").textContent = s.total;
    el("stat-avg").textContent = s.average;
    el("stat-best").textContent = s.best;
    el("stat-group").textContent = s.group_size_norm;

    window.TargetDraw.draw(canvas, rings, data.shots, { mpi: s.mpi });

    const list = el("shot-list");
    list.innerHTML = "";
    data.shots.slice().reverse().forEach((shot, i) => {
        const li = document.createElement("li");
        const n = data.shots.length - i;
        const ring = shot.ring === 0 ? "miss" : "ring " + shot.ring;
        li.innerHTML =
            `<span>#${n} &middot; ${ring}</span>` +
            `<span class="pts">${shot.points}</span>`;
        list.appendChild(li);
    });
}

async function poll() {
    try {
        const res = await fetch("/api/session/current");
        render(await res.json());
    } catch (e) {
        // Ignore transient network errors during polling.
    }
}

async function startSession() {
    const name = el("session-name").value;
    const userId = el("session-user").value;
    await fetch("/api/session/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, user_id: userId }),
    });
    poll();
}

async function stopSession() {
    await fetch("/api/session/stop", { method: "POST" });
    poll();
}

async function undoShot() {
    await fetch("/api/session/current/undo", { method: "POST" });
    poll();
}

window.addEventListener("DOMContentLoaded", async () => {
    await loadConfig();
    await loadUsers();
    el("start-btn").addEventListener("click", startSession);
    el("stop-btn").addEventListener("click", stopSession);
    el("undo-btn").addEventListener("click", undoShot);
    el("camera-toggle").addEventListener("click", toggleCamera);
    poll();
    setInterval(poll, 1000);
});
