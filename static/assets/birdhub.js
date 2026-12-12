// Shared by every signed-in page.

// fetch() for the API. When the session has ended, go to the sign-in page and
// come back here afterwards.
async function bhFetch(path, options) {
    const response = await fetch(path, { credentials: "same-origin", ...options });
    if (response.status === 401) {
        location.assign(`/login.html?expired&next=${location.pathname}${location.search}`);
        throw new Error("signed out");
    }
    if (!response.ok) throw new Error(`${path}: ${response.status}`);
    return response;
}

async function bhJson(path) {
    return (await bhFetch(path)).json();
}

// The Pi stores local times without a zone; ask the API in the same terms.
function bhLocalTime(date) {
    return d3.timeFormat("%Y-%m-%dT%H:%M:%S")(date);
}

function bhFormatDateTime(date) {
    return date.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

// Shorter, for rows in a list: the year only when it is not this year.
function bhFormatListTime(date) {
    const year = date.getFullYear() === new Date().getFullYear() ? {} : { year: "numeric" };
    return date.toLocaleString([], { ...year, month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

// Draw a chart at the width it has on the page, so its text stays at its real
// size on a phone, and again when that width changes.
function bhResponsive(container, draw) {
    let drawn = 0;
    const run = () => {
        const style = getComputedStyle(container);
        const width = Math.floor(container.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight));
        if (width <= 0 || width === drawn) return;
        drawn = width;
        draw(width);
    };
    container.bhObserver?.disconnect();
    container.bhObserver = new ResizeObserver(() => requestAnimationFrame(run));
    container.bhObserver.observe(container);
    run();
}

document.addEventListener("DOMContentLoaded", () => {
    // Mark the current page in the navigation.
    const here = location.pathname === "/" ? "/index.html" : location.pathname;
    document.querySelectorAll(".bh-nav .nav-link").forEach(link => {
        if (link.getAttribute("href") === here) link.setAttribute("aria-current", "page");
    });
    const user = document.getElementById("bh-user");
    if (user) {
        fetch("/auth/me", { credentials: "same-origin" })
            .then(response => (response.ok ? response.json() : null))
            .then(data => { if (data) user.textContent = data.user; })
            .catch(() => {});
    }
});
