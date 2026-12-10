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
