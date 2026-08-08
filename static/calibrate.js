// Calibration page. Two modes:
//   circle - click the center then the outer edge (camera square-on).
//   quad   - click 4 outer-ring points (top, right, bottom, left) to correct
//            for a tilted / off-axis camera via a homography.
// The image is a live MJPEG stream so the target can be positioned in place.

const el = (id) => document.getElementById(id);

let mode = "circle";
let rings = [];
let natW = 0, natH = 0;
let circle = { cx: 0, cy: 0, radius: 0 };
let circleClickState = 0;   // 0 = set center, 1 = set radius
let quadPoints = [];        // up to 4 [x, y] native-pixel points
const QUAD_LABELS = ["Top", "Right", "Bottom", "Left"];

const img = el("snapshot");
const overlay = el("overlay");

const HINTS = {
    circle: "Click the target center, then click the outer ring edge. Or use Auto detect.",
    quad: "Click the OUTER ring at 4 points in order: top, right, bottom, left.",
};

async function loadConfig() {
    const res = await fetch("/api/config");
    const cfg = await res.json();
    rings = cfg.rings || [];
    if (!cfg.camera_available) {
        showMsg("Camera not available: " + (cfg.camera_error || "unknown"), true);
    }
    if (cfg.calibration && cfg.calibration.mode === "quad") {
        setMode("quad");
        quadPoints = (cfg.calibration.points || []).slice();
    } else if (cfg.calibration) {
        circle = {
            cx: cfg.calibration.cx,
            cy: cfg.calibration.cy,
            radius: cfg.calibration.radius,
        };
        syncCircleInputs();
    }
}

function startStream() {
    img.src = "/api/stream.mjpg?overlay=0&t=" + Date.now();
}

function setMode(m) {
    mode = m;
    document.querySelector(`input[name=mode][value=${m}]`).checked = true;
    el("mode-hint").textContent = HINTS[m];
    el("circle-fields").classList.toggle("hidden", m !== "circle");
    el("quad-fields").classList.toggle("hidden", m !== "quad");
    drawOverlay();
}

function scale() {
    return natW ? img.clientWidth / natW : 1;
}

function sizeOverlay() {
    overlay.width = img.clientWidth;
    overlay.height = img.clientHeight;
    overlay.style.width = img.clientWidth + "px";
    overlay.style.height = img.clientHeight + "px";
}

function drawOverlay() {
    sizeOverlay();
    const ctx = overlay.getContext("2d");
    ctx.clearRect(0, 0, overlay.width, overlay.height);
    const k = scale();

    if (mode === "circle") {
        if (!circle.radius) return;
        const cx = circle.cx * k;
        const cy = circle.cy * k;
        rings.slice().sort((a, b) => b.outer_fraction - a.outer_fraction)
            .forEach((ring) => {
                ctx.strokeStyle = "rgba(67, 209, 122, 0.8)";
                ctx.lineWidth = 1;
                ctx.beginPath();
                ctx.arc(cx, cy, circle.radius * ring.outer_fraction * k, 0, 6.283);
                ctx.stroke();
            });
        drawCross(ctx, cx, cy);
    } else {
        // Quad: draw collected points and the polygon between them.
        if (quadPoints.length) {
            ctx.strokeStyle = "rgba(79, 157, 255, 0.9)";
            ctx.lineWidth = 2;
            ctx.beginPath();
            quadPoints.forEach((p, i) => {
                const x = p[0] * k, y = p[1] * k;
                if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
            });
            if (quadPoints.length === 4) ctx.closePath();
            ctx.stroke();
        }
        quadPoints.forEach((p, i) => {
            const x = p[0] * k, y = p[1] * k;
            ctx.fillStyle = "#ff8000";
            ctx.beginPath();
            ctx.arc(x, y, 6, 0, 6.283);
            ctx.fill();
            ctx.fillStyle = "#fff";
            ctx.font = "12px system-ui";
            ctx.fillText(QUAD_LABELS[i], x + 9, y + 4);
        });
    }
}

function drawCross(ctx, x, y) {
    ctx.strokeStyle = "#ffdc78";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(x - 10, y); ctx.lineTo(x + 10, y);
    ctx.moveTo(x, y - 10); ctx.lineTo(x, y + 10);
    ctx.stroke();
}

function syncCircleInputs() {
    el("cx").value = Math.round(circle.cx);
    el("cy").value = Math.round(circle.cy);
    el("radius").value = Math.round(circle.radius);
}

function readCircleInputs() {
    circle.cx = parseFloat(el("cx").value) || 0;
    circle.cy = parseFloat(el("cy").value) || 0;
    circle.radius = parseFloat(el("radius").value) || 0;
    drawOverlay();
}

function updateQuadList() {
    const items = el("point-list").querySelectorAll("li span");
    items.forEach((span, i) => {
        span.textContent = quadPoints[i]
            ? ` (${Math.round(quadPoints[i][0])}, ${Math.round(quadPoints[i][1])})`
            : "";
    });
}

function onClick(ev) {
    const rect = overlay.getBoundingClientRect();
    const k = scale() || 1;
    const nx = (ev.clientX - rect.left) / k;
    const ny = (ev.clientY - rect.top) / k;

    if (mode === "circle") {
        if (circleClickState === 0) {
            circle.cx = nx; circle.cy = ny; circleClickState = 1;
            showMsg("Center set. Now click the outer ring edge.");
        } else {
            circle.radius = Math.hypot(nx - circle.cx, ny - circle.cy);
            circleClickState = 0;
            showMsg("Radius set. Save to store.");
        }
        syncCircleInputs();
    } else {
        if (quadPoints.length >= 4) quadPoints = [];
        quadPoints.push([nx, ny]);
        updateQuadList();
        showMsg(
            quadPoints.length < 4
                ? `Now click the ${QUAD_LABELS[quadPoints.length]} edge.`
                : "All 4 points set. Save to store."
        );
    }
    drawOverlay();
}

function showMsg(text, isError) {
    const box = el("calib-msg");
    box.textContent = text;
    box.classList.toggle("hidden", !text);
    box.style.borderColor = isError ? "" : "var(--good)";
    box.style.color = isError ? "" : "#a9e9c4";
}

async function autoDetect() {
    setMode("circle");
    showMsg("Detecting...");
    const res = await fetch("/api/calibrate/auto", { method: "POST" });
    const data = await res.json();
    if (!res.ok) {
        showMsg(data.error || "Auto-detect failed", true);
        return;
    }
    circle = {
        cx: data.calibration.cx,
        cy: data.calibration.cy,
        radius: data.calibration.radius,
    };
    syncCircleInputs();
    drawOverlay();
    showMsg("Target detected. Save to confirm.");
}

async function save() {
    let url, body;
    if (mode === "circle") {
        url = "/api/calibrate/manual";
        body = { cx: circle.cx, cy: circle.cy, radius: circle.radius,
                 width: natW, height: natH };
    } else {
        if (quadPoints.length !== 4) {
            showMsg("Click all 4 points first.", true);
            return;
        }
        url = "/api/calibrate/perspective";
        body = { points: quadPoints, width: natW, height: natH };
    }
    const res = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) {
        showMsg(data.error || "Save failed", true);
        return;
    }
    showMsg("Calibration saved.");
}

function resetPoints() {
    if (mode === "circle") {
        circle = { cx: 0, cy: 0, radius: 0 };
        circleClickState = 0;
        syncCircleInputs();
    } else {
        quadPoints = [];
        updateQuadList();
    }
    drawOverlay();
    showMsg("");
}

img.addEventListener("load", () => {
    if (img.naturalWidth) {
        natW = img.naturalWidth;
        natH = img.naturalHeight;
    }
    drawOverlay();
});
img.addEventListener("error", () => {
    showMsg("Could not load camera stream. Is a camera connected?", true);
});

overlay.addEventListener("click", onClick);
window.addEventListener("resize", drawOverlay);

window.addEventListener("DOMContentLoaded", async () => {
    document.querySelectorAll("input[name=mode]").forEach((r) =>
        r.addEventListener("change", (e) => setMode(e.target.value))
    );
    el("reset-btn").addEventListener("click", resetPoints);
    el("auto-btn").addEventListener("click", autoDetect);
    el("save-btn").addEventListener("click", save);
    ["cx", "cy", "radius"].forEach((id) =>
        el(id).addEventListener("input", readCircleInputs)
    );
    await loadConfig();
    setMode(mode);
    updateQuadList();
    startStream();
});
