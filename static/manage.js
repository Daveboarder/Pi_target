// Manage page: create, rename and delete shooters (users).

const el = (id) => document.getElementById(id);

function showMsg(text, isError) {
    const box = el("user-msg");
    box.textContent = text;
    box.classList.toggle("hidden", !text);
    box.style.borderColor = isError ? "" : "var(--good)";
    box.style.color = isError ? "" : "#a9e9c4";
}

async function loadUsers() {
    const res = await fetch("/api/users");
    const { users } = await res.json();
    const tbody = el("user-rows");
    tbody.innerHTML = "";
    users.forEach((u) => {
        const tr = document.createElement("tr");
        tr.innerHTML =
            `<td>${escapeHtml(u.name)}</td>` +
            `<td>${u.session_count}</td>` +
            `<td class="row-actions">` +
            `<button data-act="rename" data-id="${u.id}">Rename</button>` +
            `<button class="danger" data-act="delete" data-id="${u.id}" ` +
            `data-name="${escapeHtml(u.name)}" data-count="${u.session_count}">Delete</button>` +
            `</td>`;
        tbody.appendChild(tr);
    });

    tbody.querySelectorAll("button").forEach((b) => {
        b.addEventListener("click", onAction);
    });
}

async function onAction(ev) {
    const btn = ev.currentTarget;
    const id = btn.dataset.id;
    if (btn.dataset.act === "rename") {
        const name = prompt("New name:");
        if (!name) return;
        const res = await fetch("/api/users/" + id, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ name }),
        });
        if (!res.ok) {
            const d = await res.json();
            showMsg(d.error || "Rename failed", true);
            return;
        }
        showMsg("Renamed.");
        loadUsers();
    } else if (btn.dataset.act === "delete") {
        const count = parseInt(btn.dataset.count, 10);
        let cascade = false;
        if (count > 0) {
            if (!confirm(
                `${btn.dataset.name} has ${count} session(s). Delete the ` +
                `shooter AND all their sessions? This cannot be undone.`
            )) return;
            cascade = true;
        } else if (!confirm(`Delete ${btn.dataset.name}?`)) {
            return;
        }
        const res = await fetch(
            "/api/users/" + id + (cascade ? "?cascade=1" : ""),
            { method: "DELETE" }
        );
        if (!res.ok) {
            const d = await res.json();
            showMsg(d.error || "Delete failed", true);
            return;
        }
        showMsg("Deleted.");
        loadUsers();
    }
}

async function addUser() {
    const name = el("new-user").value.trim();
    if (!name) return;
    const res = await fetch("/api/users", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name }),
    });
    const data = await res.json();
    if (!res.ok) {
        showMsg(data.error || "Could not add user", true);
        return;
    }
    el("new-user").value = "";
    showMsg("Added " + data.user.name + ".");
    loadUsers();
}

function escapeHtml(str) {
    const div = document.createElement("div");
    div.textContent = str;
    return div.innerHTML;
}

window.addEventListener("DOMContentLoaded", () => {
    el("add-user-btn").addEventListener("click", addUser);
    el("new-user").addEventListener("keydown", (e) => {
        if (e.key === "Enter") addUser();
    });
    loadUsers();
});
