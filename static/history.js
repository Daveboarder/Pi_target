// History page: list past sessions and show a detailed view + score chart.

let rings = [];
let chartReady = false;
let selectedId = null;

const el = (id) => document.getElementById(id);

google.charts.load("current", { packages: ["corechart"] });
google.charts.setOnLoadCallback(() => { chartReady = true; });

async function loadConfig() {
    const res = await fetch("/api/config");
    const cfg = await res.json();
    rings = cfg.rings || [];
}

async function loadUserFilter() {
    const res = await fetch("/api/users");
    const { users } = await res.json();
    const sel = el("user-filter");
    users.forEach((u) => {
        const opt = document.createElement("option");
        opt.value = u.id;
        opt.textContent = u.name;
        sel.appendChild(opt);
    });
    sel.addEventListener("change", () => {
        selectedId = null;
        loadSessions();
    });
}

async function loadSessions() {
    const uid = el("user-filter").value;
    const url = "/api/sessions" + (uid ? "?user_id=" + uid : "");
    const res = await fetch(url);
    const { sessions } = await res.json();
    const tbody = el("session-rows");
    tbody.innerHTML = "";
    sessions.forEach((s) => {
        const tr = document.createElement("tr");
        tr.dataset.id = s.id;
        if (s.id === selectedId) tr.classList.add("selected");
        const started = (s.started_at || "").replace("T", " ").replace("+00:00", "");
        tr.innerHTML =
            `<td>${escapeHtml(s.name)}</td>` +
            `<td>${escapeHtml(s.user_name || "-")}</td>` +
            `<td>${started}</td>` +
            `<td>${s.shot_count}</td>` +
            `<td>${s.total_points}</td>` +
            `<td>${s.avg_points}</td>` +
            `<td><span class="del" data-id="${s.id}">&times;</span></td>`;
        tr.addEventListener("click", (ev) => {
            if (ev.target.classList.contains("del")) return;
            selectSession(s.id);
        });
        tbody.appendChild(tr);
    });

    tbody.querySelectorAll(".del").forEach((d) => {
        d.addEventListener("click", async (ev) => {
            ev.stopPropagation();
            const id = parseInt(ev.target.dataset.id, 10);
            if (!confirm("Delete this session?")) return;
            await fetch("/api/session/" + id, { method: "DELETE" });
            if (selectedId === id) selectedId = null;
            loadSessions();
        });
    });

    if (selectedId === null && sessions.length) {
        selectSession(sessions[0].id);
    }
}

async function selectSession(id) {
    selectedId = id;
    document.querySelectorAll("#session-rows tr").forEach((tr) => {
        tr.classList.toggle("selected", parseInt(tr.dataset.id, 10) === id);
    });

    const res = await fetch("/api/session/" + id);
    const data = await res.json();

    el("detail-title").textContent =
        data.session.name + " (" + (data.session.user_name || "-") + ")";
    el("d-count").textContent = data.stats.count;
    el("d-total").textContent = data.stats.total;
    el("d-avg").textContent = data.stats.average;
    el("d-group").textContent = data.stats.group_size_norm;

    window.TargetDraw.draw(el("detail-target"), rings, data.shots, {
        mpi: data.stats.mpi,
        numbered: true,
    });

    drawChart(data.shots);
}

function drawChart(shots) {
    if (!chartReady) {
        setTimeout(() => drawChart(shots), 200);
        return;
    }
    const rows = [["Shot", "Points", "Cumulative"]];
    let cum = 0;
    shots.forEach((s, i) => {
        cum += s.points;
        rows.push([String(i + 1), s.points, cum]);
    });
    if (shots.length === 0) rows.push(["0", 0, 0]);

    const data = google.visualization.arrayToDataTable(rows);
    const options = {
        title: "Score progression",
        backgroundColor: "transparent",
        legend: { position: "bottom", textStyle: { color: "#9aa4b2" } },
        titleTextStyle: { color: "#e6e9ef" },
        hAxis: { textStyle: { color: "#9aa4b2" }, title: "Shot" },
        vAxis: { textStyle: { color: "#9aa4b2" } },
        colors: ["#ff5c5c", "#4f9dff"],
        series: { 1: { targetAxisIndex: 1, type: "line" } },
    };
    const chart = new google.visualization.ComboChart(el("score-chart"));
    chart.draw(data, options);
}

function escapeHtml(str) {
    const div = document.createElement("div");
    div.textContent = str;
    return div.innerHTML;
}

window.addEventListener("DOMContentLoaded", async () => {
    await loadConfig();
    await loadUserFilter();
    await loadSessions();
});
