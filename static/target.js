// Shared target-diagram renderer used by the live and history pages.
// Draws concentric scoring rings and plots hits by their normalized
// coordinates (x_norm, y_norm are distances from center in units of radius).

window.TargetDraw = (function () {
    function draw(canvas, rings, shots, options) {
        options = options || {};
        const ctx = canvas.getContext("2d");
        const w = canvas.width;
        const h = canvas.height;
        const cx = w / 2;
        const cy = h / 2;
        // Leave a margin so hits slightly outside the target still show.
        const R = Math.min(w, h) / 2 - 12;

        ctx.clearRect(0, 0, w, h);

        // Background.
        ctx.fillStyle = "#12161c";
        ctx.fillRect(0, 0, w, h);

        // Rings: iterate outermost -> innermost so inner rings paint on top.
        const ordered = rings.slice().sort(
            (a, b) => b.outer_fraction - a.outer_fraction
        );
        ordered.forEach((ring, i) => {
            const r = R * ring.outer_fraction;
            ctx.beginPath();
            ctx.arc(cx, cy, r, 0, Math.PI * 2);
            const shade = 20 + Math.round((i / ordered.length) * 40);
            ctx.fillStyle = `rgb(${shade + 20}, ${shade + 26}, ${shade + 34})`;
            ctx.fill();
            ctx.lineWidth = 1;
            ctx.strokeStyle = "rgba(180, 190, 205, 0.35)";
            ctx.stroke();

            // Point label along the top of each ring band.
            ctx.fillStyle = "rgba(220, 226, 235, 0.55)";
            ctx.font = "11px system-ui, sans-serif";
            ctx.textAlign = "center";
            ctx.fillText(ring.points, cx, cy - r + 13);
        });

        // Center cross.
        ctx.strokeStyle = "rgba(255, 220, 120, 0.7)";
        ctx.beginPath();
        ctx.moveTo(cx - 8, cy); ctx.lineTo(cx + 8, cy);
        ctx.moveTo(cx, cy - 8); ctx.lineTo(cx, cy + 8);
        ctx.stroke();

        // Mean point of impact.
        if (options.mpi) {
            const mx = cx + options.mpi.x * R;
            const my = cy + options.mpi.y * R;
            ctx.strokeStyle = "#4f9dff";
            ctx.lineWidth = 2;
            ctx.beginPath();
            ctx.arc(mx, my, 9, 0, Math.PI * 2);
            ctx.stroke();
        }

        // Hits.
        (shots || []).forEach((s, idx) => {
            const x = cx + s.x_norm * R;
            const y = cy + s.y_norm * R;
            const isLast = idx === shots.length - 1;
            ctx.beginPath();
            ctx.arc(x, y, isLast ? 7 : 5, 0, Math.PI * 2);
            ctx.fillStyle = isLast ? "#ff5c5c" : "rgba(255, 92, 92, 0.75)";
            ctx.fill();
            ctx.lineWidth = 1.5;
            ctx.strokeStyle = "#fff";
            ctx.stroke();

            if (options.numbered) {
                ctx.fillStyle = "#fff";
                ctx.font = "10px system-ui, sans-serif";
                ctx.textAlign = "center";
                ctx.textBaseline = "middle";
                ctx.fillText(idx + 1, x, y);
                ctx.textBaseline = "alphabetic";
            }
        });
    }

    return { draw };
})();
