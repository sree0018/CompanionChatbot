(() => {
  const log = document.getElementById("log");
  const form = document.getElementById("composer");
  const input = document.getElementById("input");
  const sendBtn = document.getElementById("send");
  const csrf = document.querySelector('meta[name="csrf-token"]').content;

  // textContent (never innerHTML) so nothing a user or the AI writes can inject markup.
  function addBubble(role, text, extraClass = "") {
    const el = document.createElement("div");
    el.className = `bubble ${role} ${extraClass}`.trim();
    el.textContent = text;
    log.appendChild(el);
    log.scrollTop = log.scrollHeight;
    return el;
  }

  async function api(path, options = {}) {
    const res = await fetch(path, {
      ...options,
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
    });
    if (res.status === 401) { window.location = "/login"; throw new Error("logged out"); }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || "Something went wrong. Please try again.");
    return data;
  }

  async function loadHistory() {
    try {
      const { messages } = await api("/api/history");
      if (messages.length === 0) addBubble("bot", "Hi, I'm here to listen. How are you feeling today?");
      messages.forEach((m) => addBubble(m.role, m.text));
    } catch (e) { addBubble("bot", e.message); }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const text = input.value.trim();
    if (!text) return;
    input.value = "";
    input.style.height = "auto";
    addBubble("user", text);
    sendBtn.disabled = true;
    const typing = addBubble("bot", "Companion is typing…", "typing");
    try {
      const data = await api("/api/chat", { method: "POST", body: JSON.stringify({ message: text }) });
      typing.remove();
      addBubble("bot", data.reply, data.source === "safety" ? "safety" : "");
    } catch (e) {
      typing.remove();
      addBubble("bot", e.message);
    } finally {
      sendBtn.disabled = false;
      input.focus();
    }
  });

  // Enter sends, Shift+Enter makes a new line; the box grows with the text.
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); form.requestSubmit(); }
  });
  input.addEventListener("input", () => {
    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight, 140) + "px";
  });

  document.getElementById("clear").addEventListener("click", async () => {
    if (!confirm("Delete your whole conversation history? This can't be undone.")) return;
    try {
      await api("/api/history", { method: "DELETE" });
      log.replaceChildren();
      addBubble("bot", "Your history has been cleared. How are you feeling today?");
    } catch (e) { addBubble("bot", e.message); }
  });

  loadHistory();
})();
