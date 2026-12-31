const THREAD_KEY = "brewnest_thread_id";
const WELCOME = "Hello! Welcome to BrewNest. How can I help you today?";

const messagesEl = document.getElementById("messages");
const bannerEl = document.getElementById("status-banner");
const confirmRow = document.getElementById("confirm-row");
const thinkingEl = document.getElementById("thinking");
const chatForm = document.getElementById("chat-form");
const chatInput = document.getElementById("chat-input");
const sendButton = document.getElementById("send-button");

let busy = false;
let threadId = getOrCreateThreadId();

function getOrCreateThreadId() {
    const saved = localStorage.getItem(THREAD_KEY);
    if (saved) {
        return saved;
    }
    return startNewThread();
}

function startNewThread() {
    const nextId = crypto.randomUUID();
    localStorage.setItem(THREAD_KEY, nextId);
    return nextId;
}

function setBusy(nextBusy) {
    busy = nextBusy;
    thinkingEl.classList.toggle("hidden", !nextBusy);
    sendButton.disabled = nextBusy || chatInput.disabled;
}

function showBanner(kind, text) {
    bannerEl.className = `banner ${kind}`;
    bannerEl.replaceChildren();
    bannerEl.append(document.createTextNode(text));
}

function hideBanner() {
    bannerEl.className = "banner hidden";
    bannerEl.replaceChildren();
}

function formatAmount(amount) {
    return `₹${Number(amount).toLocaleString("en-IN")}`;
}

function renderMessages(messages) {
    messagesEl.replaceChildren();
    const items = messages.length
        ? messages
        : [{ role: "assistant", content: WELCOME }];

    for (const message of items) {
        const bubble = document.createElement("div");
        bubble.className = `bubble ${message.role}`;
        bubble.textContent = message.content;
        messagesEl.append(bubble);
    }
    messagesEl.scrollTop = messagesEl.scrollHeight;
}

const messages = document.getElementById("messages");
messages.scrollTop = messages.scrollHeight;

function renderConversation(state) {
    renderMessages(state.messages || []);
    hideBanner();
    confirmRow.classList.add("hidden");
    chatInput.disabled = Boolean(state.chat_disabled);
    sendButton.disabled = busy || chatInput.disabled;

    if (state.approval_required) {
        const parts = ["Your refund request is awaiting admin approval."];
        if (state.active_refund?.refund_id) {
            parts.push(`Refund reference: ${state.active_refund.refund_id}`);
        }
        if (state.active_refund?.amount != null) {
            parts.push(`Refund amount: ${formatAmount(state.active_refund.amount)}`);
        }
        parts.push(
            "No refund has been issued yet. Refresh the conversation to check for an updated decision."
        );
        showBanner("warn", parts.join("\n"));
        return;
    }

    if (state.unfinished_workflow) {
        showBanner(
            "warn",
            "This conversation has an unfinished operation. Please contact support before submitting another request."
        );
        return;
    }

    if (state.confirmation_required) {
        showBanner("info", "Please confirm or cancel your pending request.");
        confirmRow.classList.remove("hidden");
    }
}

async function readError(response) {
    try {
        const payload = await response.json();
        return payload.detail || "We could not complete your request.";
    } catch {
        return "We could not complete your request.";
    }
}

async function loadConversation() {
    try {
        const response = await fetch(`/api/chat/${encodeURIComponent(threadId)}`, {
            credentials: "same-origin",
        });
        if (!response.ok) {
            showBanner("error", await readError(response));
            return;
        }
        renderConversation(await response.json());
    } catch {
        showBanner(
            "error",
            "We could not complete your request. Please refresh the conversation and try again."
        );
    }
}

async function sendMessage(message) {
    const text = message.trim();
    if (!text || busy) {
        return;
    }

    setBusy(true);
    hideBanner();
    try {
        const response = await fetch("/api/chat", {
            method: "POST",
            credentials: "same-origin",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ thread_id: threadId, message: text }),
        });
        if (!response.ok) {
            const detail = await readError(response);
            await loadConversation();
            showBanner("error", detail);
            return;
        }
        renderConversation(await response.json());
        chatInput.value = "";
    } catch {
        showBanner(
            "error",
            "We could not complete your request. Please refresh the conversation and try again."
        );
    } finally {
        setBusy(false);
    }
}

document.getElementById("new-conversation").addEventListener("click", () => {
    threadId = startNewThread();
    loadConversation();
});

document.getElementById("confirm-action").addEventListener("click", () => {
    sendMessage("confirm");
});

document.getElementById("cancel-action").addEventListener("click", () => {
    sendMessage("cancel");
});

chatForm.addEventListener("submit", (event) => {
    event.preventDefault();
    sendMessage(chatInput.value);
});

chatInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        sendMessage(chatInput.value);
    }
});

loadConversation();
