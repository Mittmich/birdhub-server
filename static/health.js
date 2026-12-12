// Pi health page: status, latest readings, history charts and events.
// All server times are UTC ("...Z"); they are shown in the browser's time zone.

const HEALTH_STATES = {
    ok: { label: "Running", icon: "✓", tone: "good", text: "Reporting normally." },
    warning: { label: "Needs attention", icon: "!", tone: "warning", text: "Running, with the problems below." },
    offline: { label: "Offline", icon: "✕", tone: "critical", text: "No reports: the Pi or pigeonator may be down, or the network." },
    stopped: { label: "Stopped", icon: "■", tone: "neutral", text: "pigeonator shut down cleanly (for example for the night)." },
    unknown: { label: "No reports yet", icon: "?", tone: "neutral", text: "pigeonator has not sent any diagnostics." },
};

// A gap longer than this between readings is drawn as a break in the line.
const GAP_MS = 5 * 60 * 1000;

const CHARTS = [
    { id: "chart-temp", field: "cpu_temp_c", title: "CPU temperature", unit: "°C", digits: 1,
      domain: values => [Math.min(30, d3.min(values)), Math.max(90, d3.max(values))],
      reference: { value: 80, label: "warning 80 °C" } },
    { id: "chart-cpu", field: "cpu_percent", title: "CPU usage", unit: "%", digits: 0, domain: () => [0, 100] },
    { id: "chart-mem", field: "mem_used_percent", title: "Memory used", unit: "%", digits: 0, domain: () => [0, 100] },
    { id: "chart-inference", field: "inference_ms", title: "Detection time per frame", unit: "ms", digits: 0,
      domain: values => [0, d3.max(values) * 1.1 || 1] },
];

const TILES = [
    { field: "cpu_temp_c", label: "CPU temperature", format: v => `${v.toFixed(1)} °C` },
    { field: "cpu_percent", label: "CPU usage", format: v => `${v.toFixed(0)} %` },
    { field: "load_1m", label: "Load (1 min)", format: v => v.toFixed(2) },
    { field: "mem_used_percent", label: "Memory used", format: v => `${v.toFixed(0)} %` },
    { field: "disk_used_percent", label: "Disk used", format: v => `${v.toFixed(0)} %` },
    { field: "capture_fps", label: "Camera", format: v => `${v.toFixed(1)} fps` },
    { field: "inference_ms", label: "Detection time", format: v => `${v.toFixed(0)} ms` },
    { field: "throttled", label: "Throttling", format: formatThrottled },
];

let healthDevice = null;
let healthHours = 24;

function formatThrottled(value) {
    if (value & 0xf) return "now";
    if (value & 0xf0000) return "since boot";
    return "none";
}

function formatDuration(ms) {
    const minutes = Math.round(ms / 60000);
    if (minutes < 1) return "just now";
    if (minutes < 60) return `${minutes} min`;
    const hours = Math.floor(minutes / 60);
    if (hours < 48) return `${hours} h ${minutes % 60} min`;
    return `${Math.floor(hours / 24)} days`;
}

function formatTime(date) {
    return date.toLocaleString([], { dateStyle: "short", timeStyle: "short" });
}

function el(tag, attributes = {}, text) {
    const node = document.createElement(tag);
    Object.entries(attributes).forEach(([key, value]) => node.setAttribute(key, value));
    if (text !== undefined) node.textContent = text;
    return node;
}

const getJson = bhJson;

function deviceQuery() {
    return healthDevice ? `device=${encodeURIComponent(healthDevice)}&` : "";
}

// --- status and tiles ---------------------------------------------------------

function renderStatus(status) {
    const state = HEALTH_STATES[status.state] || HEALTH_STATES.unknown;
    const box = document.getElementById("health-status");
    box.dataset.tone = state.tone;
    document.getElementById("health-icon").textContent = state.icon;
    document.getElementById("health-label").textContent = state.label;
    document.getElementById("health-text").textContent = state.text;

    const facts = document.getElementById("health-facts");
    facts.replaceChildren();
    const now = Date.now();
    if (status.last_seen) {
        facts.append(el("span", {}, `Last report ${formatDuration(now - new Date(status.last_seen))} ago` +
            (status.last_event ? ` (${status.last_event})` : "")));
    }
    if (status.started_at && (status.state === "ok" || status.state === "warning")) {
        facts.append(el("span", {}, `Running since ${formatTime(new Date(status.started_at))}`));
    }
    if (status.version) facts.append(el("span", {}, `Version ${status.version}`));

    const problems = document.getElementById("health-problems");
    problems.replaceChildren(...(status.problems || []).map(problem => {
        const item = el("li", { "data-tone": problem.level });
        item.append(el("span", { class: "problem-icon", "aria-hidden": "true" }, problem.level === "critical" ? "✕" : "!"));
        item.append(el("span", {}, problem.text));
        return item;
    }));

    const tiles = document.getElementById("health-tiles");
    const metrics = status.metrics || {};
    tiles.replaceChildren(...TILES.map(tile => {
        const value = metrics[tile.field];
        const card = el("div", { class: "health-tile" });
        card.append(el("div", { class: "tile-label" }, tile.label));
        card.append(el("div", { class: "tile-value" }, value === null || value === undefined ? "–" : tile.format(value)));
        return card;
    }));
    document.getElementById("health-tiles-time").textContent = status.metrics_at
        ? `Latest readings from ${formatTime(new Date(status.metrics_at))}` : "";
}

// --- charts -------------------------------------------------------------------

function drawLineChart(spec, history) {
    const container = document.getElementById(spec.id);
    bhResponsive(container, width => drawLineChartAt(container, spec, history, width));
}

function drawLineChartAt(container, spec, history, chartWidth) {
    container.replaceChildren();
    container.append(el("h3", { class: "chart-title" }, `${spec.title} (${spec.unit})`));
    const points = history
        .filter(d => d[spec.field] !== null && d[spec.field] !== undefined)
        .map(d => ({ time: new Date(d.received_at), value: d[spec.field] }));
    if (points.length === 0) {
        container.append(el("p", { class: "chart-empty" }, "No readings in this period."));
        return;
    }

    const margin = { top: 12, right: 16, bottom: 28, left: 44 };
    const width = chartWidth, height = chartWidth < 420 ? 200 : 220;
    const innerWidth = width - margin.left - margin.right;
    const innerHeight = height - margin.top - margin.bottom;
    const end = new Date();
    const start = new Date(end - healthHours * 3600 * 1000);

    const x = d3.scaleTime().domain([start, end]).range([0, innerWidth]);
    const y = d3.scaleLinear().domain(spec.domain(points.map(p => p.value))).nice().range([innerHeight, 0]);

    const svg = d3.select(container).append("svg")
        .attr("viewBox", `0 0 ${width} ${height}`)
        .attr("class", "health-chart")
        .attr("role", "img")
        .attr("aria-label", `${spec.title} over the last ${healthHours} hours`);
    const g = svg.append("g").attr("transform", `translate(${margin.left},${margin.top})`);

    g.append("g").attr("class", "grid")
        .call(d3.axisLeft(y).ticks(4).tickSize(-innerWidth).tickFormat(""));
    g.append("g").attr("class", "axis").attr("transform", `translate(0,${innerHeight})`)
        .call(d3.axisBottom(x).ticks(Math.max(2, Math.min(5, Math.floor(innerWidth / 80)))).tickSizeOuter(0));
    g.append("g").attr("class", "axis").call(d3.axisLeft(y).ticks(4).tickSizeOuter(0));

    if (spec.reference && spec.reference.value <= y.domain()[1]) {
        const ry = y(spec.reference.value);
        g.append("line").attr("class", "reference")
            .attr("x1", 0).attr("x2", innerWidth).attr("y1", ry).attr("y2", ry);
        g.append("text").attr("class", "reference-label")
            .attr("x", 4).attr("y", ry - 5).attr("text-anchor", "start")
            .text(spec.reference.label);
    }

    // Break the line where the Pi was silent, so outages show as gaps. Long
    // ranges come thinned out by the server, so the threshold follows the
    // typical spacing of the readings.
    const spacing = d3.median(points.slice(1), (p, i) => p.time - points[i].time) || 0;
    const gapMs = Math.max(GAP_MS, 2.5 * spacing);
    const isGap = i => i > 0 && points[i].time - points[i - 1].time > gapMs;
    const withGaps = [];
    points.forEach((p, i) => {
        if (isGap(i)) withGaps.push({ ...p, gap: true });
        withGaps.push(p);
    });
    g.append("path").datum(withGaps).attr("class", "series")
        .attr("d", d3.line().defined(p => !p.gap).x(p => x(p.time)).y(p => y(p.value)));
    // Isolated readings (between gaps) would be invisible as a line.
    g.selectAll("circle.single").data(points.filter((p, i) =>
        (i === 0 || isGap(i)) && (i === points.length - 1 || isGap(i + 1))))
        .join("circle").attr("class", "series-dot").attr("r", 3)
        .attr("cx", p => x(p.time)).attr("cy", p => y(p.value));

    // Hover: a crosshair snaps to the nearest reading.
    const crosshair = g.append("line").attr("class", "crosshair")
        .attr("y1", 0).attr("y2", innerHeight).style("opacity", 0);
    const marker = g.append("circle").attr("class", "hover-dot").attr("r", 4.5).style("opacity", 0);
    const tooltip = d3.select(container).append("div").attr("class", "health-tooltip").style("opacity", 0);
    const bisect = d3.bisector(p => p.time).center;

    g.append("rect").attr("width", innerWidth).attr("height", innerHeight)
        .attr("fill", "transparent")
        .on("pointermove", event => {
            const [mx] = d3.pointer(event);
            const p = points[bisect(points, x.invert(mx))];
            crosshair.attr("x1", x(p.time)).attr("x2", x(p.time)).style("opacity", 1);
            marker.attr("cx", x(p.time)).attr("cy", y(p.value)).style("opacity", 1);
            const bounds = container.getBoundingClientRect();
            const scale = bounds.width / width;
            tooltip.style("opacity", 1)
                .style("left", `${(margin.left + x(p.time)) * scale + 12}px`)
                .style("top", `${(margin.top + y(p.value)) * scale + 30}px`)
                .text(`${formatTime(p.time)} · ${p.value.toFixed(spec.digits)} ${spec.unit}`);
        })
        .on("pointerleave", () => {
            crosshair.style("opacity", 0);
            marker.style("opacity", 0);
            tooltip.style("opacity", 0);
        });
}

function renderReadingsTable(history) {
    const body = document.querySelector("#health-readings tbody");
    const latest = history.slice(-100).reverse();
    const cell = (value, digits) => el("td", { class: "num" }, value === null || value === undefined ? "–" : value.toFixed(digits));
    body.replaceChildren(...latest.map(d => {
        const row = el("tr");
        row.append(el("td", {}, formatTime(new Date(d.received_at))));
        row.append(cell(d.cpu_temp_c, 1), cell(d.cpu_percent, 0), cell(d.mem_used_percent, 0),
            cell(d.disk_used_percent, 0), cell(d.capture_fps, 1), cell(d.inference_ms, 0));
        row.append(el("td", {}, d.throttled === null || d.throttled === undefined ? "–" : formatThrottled(d.throttled)));
        return row;
    }));
}

function renderEvents(events) {
    const body = document.querySelector("#health-events tbody");
    if (events.length === 0) {
        const row = el("tr");
        row.append(el("td", { colspan: "3", class: "bh-empty" }, "No events yet."));
        body.replaceChildren(row);
        return;
    }
    body.replaceChildren(...events.map(e => {
        const row = el("tr", { "data-event": e.event });
        row.append(el("td", {}, formatTime(new Date(e.received_at))));
        row.append(el("td", {}, e.event));
        row.append(el("td", {}, e.message || (e.version ? `version ${e.version}` : "")));
        return row;
    }));
}

// --- page ---------------------------------------------------------------------

async function loadDevices() {
    const devices = await getJson("/api/diagnostics/devices/");
    const select = document.getElementById("health-device");
    select.replaceChildren(...devices.map(d => el("option", { value: d.device }, d.device)));
    select.parentElement.hidden = devices.length < 2;
    if (!healthDevice && devices.length) healthDevice = devices[0].device;
    select.value = healthDevice || "";
}

async function refreshHealth() {
    try {
        const [status, history, events] = await Promise.all([
            getJson(`/api/diagnostics/status/?${deviceQuery()}`),
            getJson(`/api/diagnostics/history/?${deviceQuery()}hours=${healthHours}`),
            getJson(`/api/diagnostics/events/?${deviceQuery()}limit=30`),
        ]);
        renderStatus(status);
        CHARTS.forEach(spec => drawLineChart(spec, history));
        renderReadingsTable(history);
        renderEvents(events);
        document.getElementById("health-error").hidden = true;
    } catch (error) {
        if (error.message === "signed out") return;
        const box = document.getElementById("health-error");
        box.textContent = `Could not load diagnostics: ${error.message}`;
        box.hidden = false;
    }
}

async function initHealthPage() {
    const requested = Number(new URLSearchParams(location.search).get("hours"));
    if (requested > 0) healthHours = requested;
    document.querySelectorAll("#health-range button").forEach(b =>
        b.setAttribute("aria-pressed", String(Number(b.dataset.hours) === healthHours)));
    document.querySelectorAll("#health-range button").forEach(button => {
        button.addEventListener("click", () => {
            healthHours = Number(button.dataset.hours);
            document.querySelectorAll("#health-range button").forEach(b =>
                b.setAttribute("aria-pressed", String(b === button)));
            refreshHealth();
        });
    });
    document.getElementById("health-device").addEventListener("change", event => {
        healthDevice = event.target.value;
        refreshHealth();
    });
    try {
        await loadDevices();
    } catch (error) {
        // refreshHealth reports the error
    }
    await refreshHealth();
    setInterval(refreshHealth, 60 * 1000);
}
