// Overview page: bird tracks per day and per month.

// Every day (or month) from start to end, with 0 where nothing was detected.
function fillPeriods(data, start, end, interval) {
    const step = interval === "month" ? d3.timeMonth : d3.timeDay;
    const key = interval === "month" ? d3.timeFormat("%Y-%m") : d3.timeFormat("%Y-%m-%d");
    const counts = new Map(data.map(d => [d.timestamp, +d.count]));
    return step.range(step.floor(start), step.offset(step.floor(end), 1))
        .map(date => ({ date, count: counts.get(key(date)) || 0 }));
}

// Bar with a 4 px rounded top, standing on the baseline.
function barPath(x, y, width, height) {
    const r = Math.min(4, width / 2, height);
    if (height <= 0) return "";
    return `M${x},${y + height}V${y + r}Q${x},${y} ${x + r},${y}H${x + width - r}Q${x + width},${y} ${x + width},${y + r}V${y + height}Z`;
}

function drawBarChart(container, periods, options) {
    const root = d3.select(container);
    root.selectAll("*").remove();
    const width = options.width || 560, height = width < 420 ? 220 : 260;
    const margin = { top: 12, right: 18, bottom: 28, left: 36 };
    const innerWidth = width - margin.left - margin.right;
    const innerHeight = height - margin.top - margin.bottom;

    const x = d3.scaleBand().domain(periods.map(d => d.date)).range([0, innerWidth]).paddingInner(0.3).paddingOuter(0.15);
    const max = d3.max(periods, d => d.count) || 0;
    const y = d3.scaleLinear().domain([0, Math.max(max, 4)]).nice().range([innerHeight, 0]);
    const yTicks = y.ticks(4).filter(Number.isInteger);

    const svg = root.append("svg")
        .attr("viewBox", `0 0 ${width} ${height}`)
        .attr("role", "img")
        .attr("aria-label", options.label);
    const g = svg.append("g").attr("transform", `translate(${margin.left},${margin.top})`);

    g.append("g").attr("class", "grid")
        .call(d3.axisLeft(y).tickValues(yTicks).tickSize(-innerWidth).tickFormat(""));
    g.append("g").attr("class", "axis")
        .call(d3.axisLeft(y).tickValues(yTicks).tickFormat(d3.format("d")).tickPadding(8));
    // Room for each label, so they never run into each other.
    const maxLabels = Math.max(2, Math.min(options.maxLabels, Math.floor(innerWidth / options.labelWidth)));
    const every = Math.ceil(periods.length / maxLabels);
    g.append("g").attr("class", "axis").attr("transform", `translate(0,${innerHeight})`)
        .call(d3.axisBottom(x).tickPadding(8)
            .tickValues(periods.filter((d, i) => (periods.length - 1 - i) % every === 0).map(d => d.date))
            .tickFormat(options.tickFormat));

    const tooltip = root.append("div").attr("class", "bh-tooltip");
    const columns = g.selectAll("g.column").data(periods).join("g").attr("class", "column");
    const bars = columns.append("path").attr("class", "bar")
        .attr("d", d => barPath(x(d.date), y(d.count), x.bandwidth(), innerHeight - y(d.count)));
    // Hover anywhere in the column, not only on the bar.
    columns.append("rect")
        .attr("x", d => x(d.date) - (x.step() - x.bandwidth()) / 2).attr("width", x.step())
        .attr("y", 0).attr("height", innerHeight).attr("fill", "transparent")
        .on("pointerenter", (event, d) => {
            bars.classed("is-hover", b => b === d);
            const scale = container.getBoundingClientRect().width / width;
            const left = (margin.left + x(d.date) + x.bandwidth() / 2) * scale;
            tooltip.html("").style("opacity", 1);
            tooltip.append("div").style("font-weight", 600).text(options.tooltipFormat(d.date));
            const [one, many] = options.unit || ["detection", "detections"];
            tooltip.append("div").text(`${d.count} ${d.count === 1 ? one : many}`);
            const tipWidth = tooltip.node().offsetWidth;
            tooltip.style("left", `${Math.min(Math.max(left - tipWidth / 2, 0), container.clientWidth - tipWidth)}px`)
                .style("top", `${(margin.top + y(d.count)) * scale - tooltip.node().offsetHeight - 8}px`);
        })
        .on("pointerleave", () => {
            bars.classed("is-hover", false);
            tooltip.style("opacity", 0);
        });

    if (options.table) {
        const body = d3.select(options.table).select("tbody");
        body.selectAll("tr").data(periods.slice().reverse()).join("tr")
            .html("")
            .call(rows => {
                rows.append("td").text(d => options.tooltipFormat(d.date));
                rows.append("td").attr("class", "num").text(d => d.count);
            });
    }
}

async function drawDetectionChart(container, { interval, start, end, count = "detections", ...options }) {
    const day = d3.timeFormat("%Y-%m-%d");
    // The API reads the dates as midnight; ask up to tomorrow to include today.
    const until = d3.timeDay.offset(d3.timeDay.floor(end), 1);
    try {
        const data = await bhJson(`/api/detections/aggregates/?start=${day(start)}&end=${day(until)}&interval=${interval}&count=${count}`);
        const periods = fillPeriods(data, start, end, interval);
        bhResponsive(container, width => drawBarChart(container, periods, { ...options, width }));
    } catch (error) {
        if (error.message !== "signed out") {
            container.innerHTML = '<p class="bh-empty">Could not load the counts.</p>';
        }
    }
}

function drawTwoWeekGraph(container, table) {
    const end = new Date();
    const start = d3.timeDay.offset(d3.timeDay.floor(end), -13);
    return drawDetectionChart(container, {
        interval: "day", start, end, table, maxLabels: 7, labelWidth: 64,
        count: "tracks", unit: ["track", "tracks"],
        label: "Bird tracks per day over the last two weeks",
        tickFormat: d3.timeFormat("%-d %b"),
        tooltipFormat: d3.timeFormat("%a %-d %b"),
    });
}

function drawSixMonthsGraph(container, table) {
    const end = new Date();
    const start = d3.timeMonth.offset(d3.timeMonth.floor(end), -5);
    return drawDetectionChart(container, {
        interval: "month", start, end, table, maxLabels: 6, labelWidth: 40,
        count: "tracks", unit: ["track", "tracks"],
        label: "Bird tracks per month over the last six months",
        tickFormat: d3.timeFormat("%b"),
        tooltipFormat: d3.timeFormat("%B %Y"),
    });
}
