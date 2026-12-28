(() => {
  const $ = (id) => document.getElementById(id);
  const log = $("log"), form = $("composer"), input = $("input"), sendBtn = $("send"), announcer = $("announcer");
  const csrf = document.querySelector('meta[name="csrf-token"]').content;
  const root = document.documentElement;
  const store = {
    get: (k) => { try { return localStorage.getItem(k); } catch { return null; } },
    set: (k, v) => { try { v === null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch { /* blocked */ } },
  };

  const TOOL_LABELS = {
    search_knowledge_base: "Looking in the knowledge base…",
    get_helplines: "Finding helplines…",
    log_mood: "Noting your mood…",
    get_mood_history: "Looking at your mood history…",
    remember_fact: "Remembering that…",
    forget_fact: "Forgetting that…",
    start_exercise: "Setting up an exercise…",
  };
  // [icon, title shown, what is sent, one-line hint]
  const STARTERS = [
    ["wind", "I'm feeling anxious", "I'm feeling anxious", "Talk it through, one step at a time"],
    ["bed-double", "I can't sleep", "I can't sleep", "Ideas for winding down tonight"],
    ["message-circle", "I just need to vent", "I just need to vent", "No fixing, just listening"],
    ["leaf", "Breathe with me", "Guide me through a breathing exercise", "A short guided exercise"],
  ];

  // Always textContent / DOM nodes, never innerHTML: nothing a user, document or model writes can inject markup.
  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  const SVG = "http://www.w3.org/2000/svg";
  function svg(tag, attrs) {
    const node = document.createElementNS(SVG, tag);
    Object.entries(attrs).forEach(([k, v]) => node.setAttribute(k, v));
    return node;
  }
  function icon(name) {
    const node = svg("svg", { class: "icon", "aria-hidden": "true" });
    node.appendChild(svg("use", { href: `/static/icons.svg#${name}` }));
    return node;
  }
  const scrollDown = () => { log.scrollTop = log.scrollHeight; };

  // One polite live region for the whole page (never aria-live on the log): announce finished replies only,
  // because text that arrives word by word is read out in a confusing stutter.
  function announce(text) {
    announcer.textContent = "";
    setTimeout(() => { announcer.textContent = text; }, 60);
  }

  // ---- preferences -------------------------------------------------------------------
  const themeSelect = $("theme"), feelingsBox = $("pref-feelings"), motionBox = $("pref-motion");
  themeSelect.value = store.get("theme") || "auto";
  feelingsBox.checked = store.get("feelings") !== "off";
  motionBox.checked = store.get("motion") === "reduce";
  themeSelect.addEventListener("change", () => {
    if (themeSelect.value === "auto") { delete root.dataset.theme; store.set("theme", null); }
    else { root.dataset.theme = themeSelect.value; store.set("theme", themeSelect.value); }
  });
  feelingsBox.addEventListener("change", () => {
    if (feelingsBox.checked) { delete root.dataset.feelings; store.set("feelings", null); }
    else { root.dataset.feelings = "off"; store.set("feelings", "off"); }
  });
  motionBox.addEventListener("change", () => {
    if (motionBox.checked) { root.dataset.motion = "reduce"; store.set("motion", "reduce"); }
    else { delete root.dataset.motion; store.set("motion", null); }
  });
  const reducedMotion = () => root.dataset.motion === "reduce" || window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // The menu is a <details>: close it when something else is used.
  document.addEventListener("click", (e) => { const menu = $("menu"); if (menu.open && !menu.contains(e.target)) menu.open = false; });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") $("menu").open = false; });

  // Touch devices only: lift the message box above the on-screen keyboard (iOS Safari does not resize the page for it).
  if (window.visualViewport && window.matchMedia("(pointer: coarse)").matches) {
    const vv = window.visualViewport;
    const fit = () => {
      const covered = Math.max(0, window.innerHeight - vv.height - vv.offsetTop);
      const keyboardOpen = covered > 80;
      root.style.setProperty("--kb", keyboardOpen ? `${covered}px` : "0px");
      if (keyboardOpen) window.scrollTo(0, 0);
    };
    vv.addEventListener("resize", fit);
    vv.addEventListener("scroll", fit);
  }

  // ---- dialogs -----------------------------------------------------------------------
  const PHONE = /(\b14416\b|\b13 11 14\b|\b116 123\b|\b988\b|\b911\b|\b112\b|\b999\b|\b000\b)/g;
  // Turns helpline numbers in OUR fixed safety text into tap-to-call links (never done to model-written text).
  function linkifyPhones(node, text) {
    node.replaceChildren();
    text.split(PHONE).forEach((part, i) => {
      if (i % 2 === 0) { if (part) node.appendChild(document.createTextNode(part)); return; }
      const link = el("a", "", part);
      link.href = `tel:${part.replace(/\s/g, "")}`;
      node.appendChild(link);
    });
  }
  linkifyPhones($("help-text"), $("help-text").textContent);
  $("help-btn").addEventListener("click", () => { $("menu").open = false; $("help-dialog").showModal(); });

  function confirmDialog(title, text, okLabel) {
    const dialog = $("confirm-dialog");
    $("confirm-title").textContent = title;
    $("confirm-text").textContent = text;
    $("confirm-ok").textContent = okLabel;
    dialog.returnValue = "";
    return new Promise((resolve) => {
      dialog.addEventListener("close", () => resolve(dialog.returnValue === "ok"), { once: true });
      dialog.showModal();
    });
  }

  async function request(path, options = {}) {
    const res = await fetch(path, { ...options, headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf } });
    if (res.status === 401) { window.location = "/login"; throw new Error("Please log in again."); }
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw new Error(data.error || "Something went wrong. Please try again.");
    }
    return res;
  }
  const getJson = async (path, options) => (await request(path, options)).json();

  // Reads a Server-Sent Events response and calls onEvent for each "data: {...}" message.
  async function readEvents(response, onEvent) {
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) return;
      buffer += decoder.decode(value, { stream: true });
      const messages = buffer.split("\n\n");
      buffer = messages.pop();
      for (const m of messages) if (m.startsWith("data: ")) await onEvent(JSON.parse(m.slice(6)));   // one at a time, in order
    }
  }

  // ---- messages ----------------------------------------------------------------------
  function addMessage(role, text, extra = "") {
    const article = el("article", `msg ${role}`);
    article.appendChild(el("h2", "sr-only", role === "user" ? "You said:" : "Companion said:"));
    if (role === "bot") { const avatar = el("span", "avatar"); avatar.setAttribute("aria-hidden", "true"); avatar.appendChild(icon("heart")); article.appendChild(avatar); }
    const body = el("div", "msg-body");
    const bubble = el("div", `bubble ${role} ${extra}`.trim(), text);
    body.appendChild(bubble);
    article.appendChild(body);
    log.appendChild(article);
    scrollDown();
    return { article, body, bubble };
  }

  // The welcome screen: shown in the empty conversation, gone as soon as the first message is sent.
  function timeGreeting() {
    const h = new Date().getHours();
    return h < 5 ? "Hello" : h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
  }
  function showWelcome(title, sub) {
    if ($("welcome")) return;
    const box = el("section", "welcome");
    box.id = "welcome";
    box.setAttribute("aria-labelledby", "welcome-title");
    const badge = el("div", "welcome-badge");
    badge.setAttribute("aria-hidden", "true");
    badge.appendChild(icon("heart"));
    const heading = el("h2", "", title);
    heading.id = "welcome-title";
    const starters = el("div", "starters");
    starters.setAttribute("role", "group");
    starters.setAttribute("aria-label", "Ways to start");
    STARTERS.forEach(([name, label, message, hint]) => {
      const button = el("button", "starter");
      button.type = "button";
      const tile = el("span", "starter-icon");
      tile.appendChild(icon(name));
      const words = el("span");
      words.append(el("strong", "", label), el("small", "", hint));
      button.append(tile, words);
      button.addEventListener("click", () => { if (!sendBtn.disabled) send(message); });
      starters.appendChild(button);
    });
    box.append(badge, heading, el("p", "welcome-sub", sub), starters);
    log.appendChild(box);
  }
  const hideStarters = () => { const box = $("welcome"); if (box) box.remove(); };

  // The server holds each reply until its safety checks pass, then sends it whole. To keep the feel of
  // someone typing, we reveal the words gradually here (instantly for safety messages or reduced motion).
  function typeOut(node, text, instant) {
    return new Promise((resolve) => {
      if (instant || reducedMotion() || text.length > 700) { node.textContent = text; return resolve(); }
      const words = text.split(/(\s+)/);
      let i = 0;
      node.textContent = "";
      const tick = () => {
        node.textContent += words.slice(i, i + 4).join("");
        i += 4;
        scrollDown();
        if (i < words.length) setTimeout(tick, 35); else resolve();
      };
      tick();
    });
  }

  function pendingBubble() {
    const message = addMessage("bot", "", "pending");
    const dots = el("span", "typing");
    dots.setAttribute("aria-hidden", "true");
    dots.append(el("i"), el("i"), el("i"));
    const status = el("span", "", "Thinking…");
    message.bubble.append(dots, status);
    return { ...message, status };
  }

  async function send(text) {
    hideStarters();
    const userMsg = addMessage("user", text);
    sendBtn.disabled = true;
    const pending = pendingBubble();
    // Screen readers: say that something is happening after 5 s, then every 5 s, until the reply arrives.
    let ticks = 0;
    const reminder = setInterval(() => {
      ticks += 1;
      if (ticks === 3) pending.status.textContent = "Still working. This is taking longer than usual…";
      announce(pending.status.textContent);
    }, 5000);
    let finished = false;
    try {
      const response = await request("/api/chat", { method: "POST", body: JSON.stringify({ message: text }) });
      await readEvents(response, async (event) => {
        if (event.type === "tool") pending.status.textContent = TOOL_LABELS[event.name] || "Working…";
        if (event.type === "done") { finished = true; clearInterval(reminder); await finish(pending, userMsg, event); }
        scrollDown();
      });
      if (!finished) throw new Error("The connection dropped. Please try again.");
    } catch (error) {
      pending.bubble.classList.remove("pending");
      pending.bubble.textContent = error.message;
      announce(error.message);
    } finally {
      clearInterval(reminder);
      sendBtn.disabled = false;
      input.focus();
    }
  }

  async function finish(pending, userMsg, event) {
    const bubble = pending.bubble;
    bubble.classList.remove("pending");
    bubble.replaceChildren();
    const safety = event.source === "safety";
    if (safety) bubble.classList.add("safety");
    const feeling = event.emotion && event.emotion.top[0][0];
    if (feeling && feeling !== "neutral") userMsg.body.appendChild(el("div", "chip", `Sounds like: ${feeling}`));
    if (safety) linkifyPhones(bubble, event.reply); else await typeOut(bubble, event.reply, false);
    if (event.source === "offline") pending.body.appendChild(el("div", "meta", "Basic reply: the AI assistant is unavailable."));
    if (event.sources.length) pending.body.appendChild(el("div", "meta", `From: ${event.sources.join(", ")}`));
    if (event.exercise) showExercise(event.exercise);
    if (event.mood_logged) loadMoods();
    if (event.memory_changed) loadMemories();
    loadFeelings();
    announce(`Companion said: ${event.reply}`);
  }

  // ---- guided exercise ---------------------------------------------------------------
  function showExercise(exercise) {
    const isBreathing = exercise.steps.some((s) => /breathe/i.test(s.text));
    const card = el("section", "exercise");
    card.setAttribute("aria-label", exercise.title);
    const title = el("h3", "", exercise.title);
    const orbWrap = el("div", "orb-wrap");
    orbWrap.setAttribute("aria-hidden", "true");
    const orb = el("div", "orb");
    orbWrap.appendChild(orb);
    const instruction = el("p", "exercise-step", "Press start when you're ready.");
    const counter = el("p", "exercise-count", "");
    counter.setAttribute("aria-hidden", "true");
    const button = el("button", "btn", "Start");
    button.type = "button";
    card.append(title);
    if (isBreathing) card.append(orbWrap);
    card.append(instruction, counter, button);
    log.appendChild(card);
    scrollDown();

    // The orb grows while you breathe in, shrinks while you breathe out and holds still otherwise.
    const setOrb = (step) => {
      if (!isBreathing) return;
      orb.style.setProperty("--dur", `${step.seconds}s`);
      if (/\bin\b|inhale/i.test(step.text)) orb.style.setProperty("--scale", "1");
      else if (/\bout\b|exhale/i.test(step.text)) orb.style.setProperty("--scale", ".6");
    };
    const resetOrb = () => { orb.style.setProperty("--dur", "0.6s"); orb.style.setProperty("--scale", ".6"); };

    let timer = null;
    const stop = (message) => {
      clearInterval(timer); timer = null;
      button.textContent = "Start again"; instruction.textContent = message; counter.textContent = ""; resetOrb();
      announce(message);
    };
    button.addEventListener("click", () => {
      if (timer) { stop("Stopped."); return; }
      const steps = Array.from({ length: exercise.rounds }, () => exercise.steps).flat();
      let index = 0, left = steps[0].seconds;
      const paint = () => { instruction.textContent = steps[index].text; counter.textContent = String(left); };
      paint(); setOrb(steps[0]); announce(steps[0].text);
      button.textContent = "Stop";
      timer = setInterval(() => {
        left -= 1;
        if (left <= 0) {
          index += 1;
          if (index >= steps.length) { stop("Well done. Notice how you feel now."); return; }
          left = steps[index].seconds;
          setOrb(steps[index]);
          announce(steps[index].text);
        }
        paint();
      }, 1000);
    });
  }

  // ---- mood tracker ------------------------------------------------------------------
  const MOOD_NAMES = ["", "very low", "low", "okay", "good", "great"];
  async function loadMoods() {
    const { moods } = await getJson("/api/moods");
    const chart = $("mood-chart");
    chart.replaceChildren();
    for (let score = 1; score <= 5; score++) {
      chart.appendChild(svg("line", { x1: 4, x2: 236, y1: 92 - score * 17, y2: 92 - score * 17, class: "gridline" }));
    }
    $("mood-caption").textContent = moods.length
      ? `${moods.length} check-in${moods.length > 1 ? "s" : ""} in the last 30 days (higher is better)`
      : "No check-ins yet. Tap how you feel above.";
    const points = moods.map((m, i) => [moods.length === 1 ? 120 : 8 + (224 * i) / (moods.length - 1), 92 - m.score * 17]);
    if (points.length > 1) chart.appendChild(svg("polyline", { points: points.join(" "), class: "trend" }));
    points.forEach(([x, y], i) => {
      const dot = svg("circle", { cx: x, cy: y, r: 3.5, class: "dot" });
      const tip = svg("title", {});
      tip.textContent = `${new Date(moods[i].ts).toLocaleString()} · ${moods[i].score}/5 ${moods[i].note}`;
      dot.appendChild(tip);
      chart.appendChild(dot);
    });
  }

  $("mood-buttons").addEventListener("click", async (event) => {
    const button = event.target.closest("button[data-score]");
    if (!button) return;
    try {
      await request("/api/moods", { method: "POST", body: JSON.stringify({ score: Number(button.dataset.score) }) });
      document.querySelectorAll("#mood-buttons button").forEach((b) => b.setAttribute("aria-pressed", String(b === button)));
      await loadMoods();
      $("mood-caption").textContent = `Saved: feeling ${MOOD_NAMES[Number(button.dataset.score)]}. Thank you for checking in.`;
    } catch (error) { $("mood-caption").textContent = error.message; }
  });

  // ---- feelings over time (from the emotion model) -------------------------------------
  async function loadFeelings() {
    const { enabled, days } = await getJson("/api/insights");
    $("feelings-section").hidden = !enabled;
    if (!enabled) return;
    const chart = $("feelings-chart");
    chart.replaceChildren();
    chart.appendChild(svg("line", { x1: 4, x2: 236, y1: 45, y2: 45, class: "midline" }));
    $("feelings-caption").textContent = days.length
      ? "Estimated by an AI model from your words, so it can be wrong. Up = more positive."
      : "Nothing yet: it fills in as we talk.";
    const width = Math.min(26, 224 / Math.max(days.length, 1));
    days.forEach((day, i) => {
      const height = Math.max(2, Math.abs(day.valence) * 40);
      const bar = svg("rect", {
        x: 8 + i * (width + 2), width, height, y: day.valence >= 0 ? 45 - height : 45,
        class: `bar ${day.valence >= 0 ? "pos" : "neg"}`,
      });
      const tip = svg("title", {});
      tip.textContent = `${day.date}: mostly ${day.feeling} (${day.messages} message${day.messages > 1 ? "s" : ""})`;
      bar.appendChild(tip);
      chart.appendChild(bar);
    });
  }

  // ---- memories ----------------------------------------------------------------------
  async function loadMemories() {
    const { memories } = await getJson("/api/memories");
    const list = $("memories");
    list.replaceChildren();
    if (!memories.length) list.appendChild(el("li", "small", "Nothing yet. Ask me to remember something."));
    memories.forEach((memory) => {
      const item = el("li", "", memory.fact);
      const remove = el("button", "link", "forget");
      remove.type = "button";
      remove.setAttribute("aria-label", `Forget: ${memory.fact}`);
      remove.addEventListener("click", async () => {
        await request(`/api/memories/${encodeURIComponent(memory.id)}`, { method: "DELETE" });
        loadMemories();
      });
      item.appendChild(remove);
      list.appendChild(item);
    });
  }

  $("forget-all").addEventListener("click", async () => {
    if (!(await confirmDialog("Forget everything?", "Companion will delete everything it remembers about you.", "Forget everything"))) return;
    await request("/api/memories", { method: "DELETE" });
    loadMemories();
  });

  // ---- page wiring -------------------------------------------------------------------
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const text = input.value.trim();
    if (!text || sendBtn.disabled) return;
    input.value = "";
    input.style.height = "auto";
    send(text);
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); }
  });
  input.addEventListener("input", () => {
    input.style.height = "auto";
    input.style.height = `${Math.min(input.scrollHeight, 140)}px`;
  });

  const panel = $("panel"), toggle = $("panel-toggle");
  function setPanel(open) {
    panel.classList.toggle("open", open);
    toggle.setAttribute("aria-expanded", String(open));
    if (open) $("panel-close").focus(); else if (document.activeElement && panel.contains(document.activeElement)) toggle.focus();
  }
  toggle.addEventListener("click", () => setPanel(!panel.classList.contains("open")));
  $("panel-close").addEventListener("click", () => setPanel(false));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && panel.classList.contains("open")) setPanel(false); });

  function greet() {
    showWelcome(`${timeGreeting()}. I'm here to listen.`,
      "How are you feeling today? Share as much or as little as you like, there's no rush. You can also pick a place to start.");
  }
  $("clear").addEventListener("click", async () => {
    $("menu").open = false;
    if (!(await confirmDialog("Clear your chat history?", "This deletes your whole conversation and can't be undone.", "Clear chat"))) return;
    await request("/api/history", { method: "DELETE" });
    log.replaceChildren();
    showWelcome("A fresh start.", "Your chat history has been cleared. How are you feeling today?");
    announce("Chat history cleared.");
  });

  (async () => {
    try {
      const { messages } = await getJson("/api/history");
      if (!messages.length) greet();
      messages.forEach((m) => addMessage(m.role, m.text));
      await Promise.all([loadMoods(), loadMemories(), loadFeelings()]);
    } catch (error) { addMessage("bot", error.message); }
  })();
})();
