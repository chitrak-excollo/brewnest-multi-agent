const loginView = document.getElementById("login-view");
const dashboardView = document.getElementById("dashboard-view");
const loginForm = document.getElementById("login-form");
const loginError = document.getElementById("login-error");
const adminNotice = document.getElementById("admin-notice");
const adminError = document.getElementById("admin-error");
const adminLoading = document.getElementById("admin-loading");
const metricsEl = document.getElementById("metrics");
const pendingList = document.getElementById("pending-list");
const historyTable = document.getElementById("history-table");
const historyEmpty = document.getElementById("history-empty");
const statusFilter = document.getElementById("status-filter");
const loggedInAs = document.getElementById("logged-in-as");

let dashboard = null;
let noticeText = "";
let csrfToken = "";

function formatAmount(amount) {
    return `₹${Number(amount).toLocaleString("en-IN")}`;
}

function setHidden(element, hidden) {
    element.classList.toggle("hidden", hidden);
}

function showText(element, kind, text) {
    element.className = `banner ${kind}`;
    element.replaceChildren(document.createTextNode(text));
}

async function readError(response) {
    try {
        const payload = await response.json();
        return payload.detail || "The dashboard could not complete the operation.";
    } catch {
        return "The dashboard could not complete the operation.";
    }
}

async function api(path, options = {}) {
    const headers = {
        "Content-Type": "application/json",
        ...(options.headers || {}),
    };
    if (csrfToken && (options.method || "GET").toUpperCase() !== "GET") {
        headers["X-CSRF-Token"] = csrfToken;
    }
    const response = await fetch(path, {
        credentials: "same-origin",
        ...options,
        headers,
    });
    return response;
}

function showLogin() {
    setHidden(loginView, false);
    setHidden(dashboardView, true);
}

function showDashboard(adminId) {
    setHidden(loginView, true);
    setHidden(dashboardView, false);
    loggedInAs.textContent = `Logged in as: ${adminId}`;
}

function metricCard(label, value) {
    const card = document.createElement("article");
    card.className = "metric";
    const name = document.createElement("span");
    name.textContent = label;
    const amount = document.createElement("strong");
    amount.textContent = value;
    card.append(name, amount);
    return card;
}

function renderMetrics(metrics) {
    metricsEl.replaceChildren(
        metricCard("Total Refunds", String(metrics.total)),
        metricCard("Awaiting Approval", String(metrics.awaiting_approval)),
        metricCard("Approved", String(metrics.approved)),
        metricCard("Issued", String(metrics.issued)),
        metricCard("Rejected", String(metrics.rejected)),
        metricCard("Pending Refund Amount", formatAmount(metrics.pending_amount)),
        metricCard("Issued Mock Refund Amount", formatAmount(metrics.issued_amount)),
    );
}

function renderPending(pending) {
    pendingList.replaceChildren();
    if (!pending.length) {
        const empty = document.createElement("div");
        empty.className = "banner ok";
        empty.textContent = "No refund requests are awaiting approval.";
        pendingList.append(empty);
        return;
    }

    for (const refund of pending) {
        const card = document.createElement("article");
        card.className = "card";

        const head = document.createElement("div");
        head.className = "card-head";

        const info = document.createElement("div");
        const title = document.createElement("h3");
        title.textContent = `Order ${refund.order_id}`;
        const refundId = document.createElement("p");
        refundId.textContent = `Refund ID: ${refund.refund_id}`;
        const created = document.createElement("p");
        created.textContent = `Requested at: ${refund.created_at}`;
        info.append(title, refundId, created);

        const amount = document.createElement("strong");
        amount.textContent = formatAmount(refund.amount);
        head.append(info, amount);

        const reasonLabel = document.createElement("p");
        reasonLabel.textContent = "Refund Reason:";
        const reason = document.createElement("p");
        reason.textContent = refund.reason;

        const waiting = document.createElement("div");
        waiting.className = "banner warn";
        waiting.textContent = "Awaiting admin approval";

        card.append(head, reasonLabel, reason, waiting);

        if (!refund.can_decide) {
            const error = document.createElement("div");
            error.className = "banner error";
            error.textContent =
                "Could not identify one unique paused conversation. Manual investigation is required.";
            card.append(error);
            pendingList.append(card);
            continue;
        }

        const located = document.createElement("div");
        located.className = "banner ok";
        located.textContent = "Paused conversation located.";

        const details = document.createElement("details");
        const summary = document.createElement("summary");
        summary.textContent = "Conversation Reference";
        const thread = document.createElement("p");
        thread.textContent = refund.thread_id;
        details.append(summary, thread);

        const review = document.createElement("label");
        review.className = "checkbox-row";
        const checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        const reviewText = document.createElement("span");
        reviewText.textContent = "I have reviewed this refund request.";
        review.append(checkbox, reviewText);

        const actions = document.createElement("div");
        actions.className = "decision-row";
        const approve = document.createElement("button");
        approve.type = "button";
        approve.className = "btn btn-primary";
        approve.textContent = "Approve Refund";
        approve.disabled = true;
        const reject = document.createElement("button");
        reject.type = "button";
        reject.className = "btn btn-danger";
        reject.textContent = "Reject Refund";
        reject.disabled = true;
        checkbox.addEventListener("change", () => {
            approve.disabled = !checkbox.checked;
            reject.disabled = !checkbox.checked;
        });
        approve.addEventListener("click", () => {
            submitDecision(refund, "approved", checkbox.checked);
        });
        reject.addEventListener("click", () => {
            submitDecision(refund, "rejected", checkbox.checked);
        });
        actions.append(approve, reject);

        card.append(located, details, review, actions);
        pendingList.append(card);
    }
}

function renderHistory() {
    const selected = statusFilter.value;
    const rows = (dashboard?.refunds || []).filter((refund) =>
        selected === "All" ? true : refund.status === selected
    );

    historyTable.replaceChildren();
    setHidden(historyEmpty, rows.length > 0);
    if (!rows.length) {
        return;
    }

    const table = document.createElement("table");
    const thead = document.createElement("thead");
    const headerRow = document.createElement("tr");
    for (const heading of [
        "Refund ID",
        "Order ID",
        "Amount",
        "Reason",
        "Status",
        "Approved By",
        "Created At",
    ]) {
        const th = document.createElement("th");
        th.textContent = heading;
        headerRow.append(th);
    }
    thead.append(headerRow);

    const tbody = document.createElement("tbody");
    for (const refund of rows) {
        const tr = document.createElement("tr");
        const values = [
            refund.refund_id,
            refund.order_id,
            formatAmount(refund.amount),
            refund.reason,
            refund.status,
            refund.approved_by || "—",
            refund.created_at,
        ];
        for (const value of values) {
            const td = document.createElement("td");
            td.textContent = value;
            tr.append(td);
        }
        tbody.append(tr);
    }
    table.append(thead, tbody);
    historyTable.append(table);
}

async function loadDashboard() {
    setHidden(adminError, true);
    setHidden(adminLoading, false);
    try {
        const response = await api("/api/admin/refunds");
        if (response.status === 401) {
            showLogin();
            return;
        }
        if (!response.ok) {
            showText(adminError, "error", await readError(response));
            return;
        }
        dashboard = await response.json();
        showDashboard(dashboard.admin_id);
        renderMetrics(dashboard.metrics);
        renderPending(dashboard.pending);
        renderHistory();
        if (noticeText) {
            showText(adminNotice, "info", noticeText);
            noticeText = "";
        } else {
            setHidden(adminNotice, true);
        }
    } catch {
        showText(
            adminError,
            "error",
            "The dashboard could not complete the operation. Refresh and verify the refund status before attempting another decision."
        );
    } finally {
        setHidden(adminLoading, true);
    }
}

async function submitDecision(refund, decision, reviewed) {
    setHidden(adminError, true);
    setHidden(adminLoading, false);
    adminLoading.textContent = "Processing admin decision...";
    try {
        const response = await api(
            `/api/admin/refunds/${encodeURIComponent(refund.refund_id)}/decision`,
            {
                method: "POST",
                body: JSON.stringify({
                    thread_id: refund.thread_id,
                    decision,
                    reviewed,
                }),
            }
        );
        if (!response.ok) {
            showText(adminError, "error", await readError(response));
            return;
        }
        const result = await response.json();
        noticeText = result.answer;
        await loadDashboard();
    } catch {
        showText(
            adminError,
            "error",
            "The dashboard could not complete the operation. Refresh and verify the refund status before attempting another decision."
        );
    } finally {
        adminLoading.textContent = "Loading dashboard...";
        setHidden(adminLoading, true);
    }
}

async function boot() {
    try {
        const response = await api("/api/admin/session");
        if (response.status === 503) {
            showLogin();
            showText(loginError, "error", await readError(response));
            return;
        }
        const session = await response.json();
        if (session.authenticated) {
            csrfToken = session.csrf_token || "";
            await loadDashboard();
            return;
        }
        showLogin();
    } catch {
        showLogin();
        showText(loginError, "error", "Admin login configuration is missing.");
    }
}

loginForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    setHidden(loginError, true);
    try {
        const response = await api("/api/admin/login", {
            method: "POST",
            body: JSON.stringify({
                username: document.getElementById("admin-id").value,
                password: document.getElementById("admin-password").value,
            }),
        });
        if (!response.ok) {
            showText(loginError, "error", await readError(response));
            return;
        }
        const login = await response.json();
        csrfToken = login.csrf_token || "";
        document.getElementById("admin-password").value = "";
        await loadDashboard();
    } catch {
        showText(loginError, "error", "Invalid admin credentials.");
    }
});

document.getElementById("refresh-dashboard").addEventListener("click", () => {
    loadDashboard();
});

document.getElementById("logout").addEventListener("click", async () => {
    await api("/api/admin/logout", { method: "POST", body: "{}" });
    dashboard = null;
    csrfToken = "";
    showLogin();
});

statusFilter.addEventListener("change", renderHistory);

boot();
