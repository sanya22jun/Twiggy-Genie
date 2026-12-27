const ALLERGENS = ["gluten", "tree_nut", "peanut", "soy", "dairy", "egg", "shellfish"];
const $ = (id) => document.getElementById(id);
let token = localStorage.getItem("twiggy_token");
let sessionId = crypto.randomUUID();
const tracked = new Set();

async function api(path, opts = {}) {
  const res = await fetch(path, {
    ...opts,
    headers: { "content-type": "application/json", ...(token ? { authorization: `Bearer ${token}` } : {}) },
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || res.statusText);
  return data;
}

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
}

function addMsg(cls, text) {
  const n = el("div", `msg ${cls}`, text);
  $("log").append(n);
  $("log").scrollTop = $("log").scrollHeight;
  return n;
}

// ---- auth ----

async function authenticate(kind) {
  $("authErr").textContent = "";
  try {
    const body = { email: $("email").value, password: $("password").value };
    const { token: t } = await api(`/api/auth/${kind}`, { method: "POST", body: JSON.stringify(body) });
    token = t;
    localStorage.setItem("twiggy_token", t);
    await start();
  } catch (e) {
    $("authErr").textContent = e.message;
  }
}
$("loginBtn").onclick = () => authenticate("login");
$("signupBtn").onclick = () => authenticate("signup");
$("logout").onclick = () => { localStorage.removeItem("twiggy_token"); location.reload(); };

// ---- profile ----

for (const a of ALLERGENS) {
  const lbl = el("label");
  const box = el("input");
  box.type = "checkbox";
  box.value = a;
  lbl.append(box, a.replace("_", " "));
  $("allergenChips").append(lbl);
}

function fillProfile(u) {
  const f = $("profileForm");
  for (const k of ["name", "city", "address", "diet", "budget"]) f[k].value = u[k] ?? "";
  for (const box of $("allergenChips").querySelectorAll("input")) box.checked = u.allergens.includes(box.value);
  $("who").textContent = `${u.email || "guest"} · ${u.diet} · ${u.city}`;
}

$("profileForm").onsubmit = async (e) => {
  e.preventDefault();
  const f = e.target;
  const body = {
    name: f.name.value, city: f.city.value, address: f.address.value, diet: f.diet.value,
    budget: Number(f.budget.value) || 500,
    allergens: [...$("allergenChips").querySelectorAll("input:checked")].map((b) => b.value),
  };
  try {
    fillProfile(await api("/api/me", { method: "PUT", body: JSON.stringify(body) }));
    $("profileMsg").textContent = "Saved";
  } catch (err) {
    $("profileMsg").textContent = err.message;
  }
};

// ---- cart and orders ----

function renderCart(c) {
  const box = $("cart");
  box.replaceChildren();
  if (!c || !c.items.length) { box.textContent = "Empty"; return; }
  box.append(el("div", "", c.restaurant.name));
  for (const i of c.items) {
    const r = el("div", "row");
    r.append(el("span", "", `${i.qty} × ${i.name}`), el("span", "", `₹${i.line_total}`));
    box.append(r);
  }
  const t = el("div", "row");
  t.append(el("strong", "", "Total"), el("strong", "", `₹${c.total}`));
  box.append(t, el("div", "muted", `incl. ₹${c.delivery_fee} delivery · ETA ~${c.eta_minutes} min`));
}

async function renderOrders() {
  const list = await api("/api/orders");
  const box = $("orders");
  box.replaceChildren();
  if (!list.length) { box.textContent = "No orders yet"; return; }
  for (const o of list.slice(0, 5)) {
    const r = el("div", "row");
    r.append(el("span", "", `${o.order_id} · ${o.restaurant_name}`), el("span", "status", o.status));
    box.append(r);
    if (!["DELIVERED", "CANCELLED"].includes(o.status)) track(o.order_id);
  }
}

function track(orderId) {
  if (tracked.has(orderId)) return;
  tracked.add(orderId);
  const es = new EventSource(`/api/orders/${orderId}/stream?token=${encodeURIComponent(token)}`);
  let first = true;
  es.onmessage = (e) => {
    const o = JSON.parse(e.data);
    if (!first) addMsg("sys", `${o.order_id}: ${o.status.replaceAll("_", " ").toLowerCase()}`);
    first = false;
    renderOrders();
    if (["DELIVERED", "CANCELLED"].includes(o.status)) es.close();
  };
}

// ---- chat ----

function addTool(ev) {
  const n = el("div", "tool");
  const d = el("details");
  d.append(el("summary", "", `→ ${ev.name}`), el("div", "", JSON.stringify(ev.args)));
  n.append(d);
  $("log").append(n);
  return n;
}

async function send(text) {
  addMsg("user", text);
  const bot = addMsg("bot", "");
  let current = null;
  const res = await fetch("/api/chat", {
    method: "POST",
    headers: { "content-type": "application/json", authorization: `Bearer ${token}` },
    body: JSON.stringify({ session_id: sessionId, message: text }),
  });
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    const parts = buf.split("\n\n");
    buf = parts.pop();
    for (const p of parts) {
      if (!p.startsWith("data: ")) continue;
      const ev = JSON.parse(p.slice(6));
      if (ev.type === "text") {
        bot.textContent += ev.delta.replaceAll("**", "");
        $("log").append(bot);
      } else if (ev.type === "tool_call") {
        current = addTool(ev);
      } else if (ev.type === "tool_result" && current) {
        current.querySelector("summary").textContent += `  ${ev.ok ? "✓" : "✗"} ${ev.summary}`;
        if (!ev.ok) current.classList.add("bad");
      } else if (ev.type === "cart") {
        renderCart(ev.cart);
      } else if (ev.type === "order") {
        track(ev.order.order_id);
        renderOrders();
      } else if (ev.type === "error") {
        bot.textContent = ev.message;
      } else if (ev.type === "done") {
        speak(bot.textContent);
      }
      $("log").scrollTop = $("log").scrollHeight;
    }
  }
  if (!bot.textContent) bot.remove();
}

$("sendForm").onsubmit = (e) => {
  e.preventDefault();
  const text = $("input").value.trim();
  if (!text) return;
  $("input").value = "";
  send(text).catch((err) => addMsg("sys", err.message));
};

// ---- voice (Chrome / Edge) ----

let voiceOn = false;
function speak(text) {
  if (!voiceOn || !window.speechSynthesis || !text) return;
  const u = new SpeechSynthesisUtterance(text);
  u.lang = "en-IN";
  speechSynthesis.speak(u);
}
const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
if (!Recognition) $("mic").classList.add("hidden");
$("mic").onclick = () => {
  const r = new Recognition();
  r.lang = "en-IN";
  voiceOn = true;
  $("mic").textContent = "…";
  r.onresult = (e) => {
    const text = e.results[0][0].transcript;
    send(text).catch((err) => addMsg("sys", err.message));
  };
  r.onend = () => { $("mic").textContent = "🎤"; };
  r.start();
};

// ---- boot ----

async function start() {
  try {
    const me = await api("/api/me");
    $("auth").classList.add("hidden");
    $("app").classList.remove("hidden");
    fillProfile(me);
    renderCart(await api("/api/cart"));
    await renderOrders();
    if (!$("log").children.length) {
      addMsg("bot", "Hi! Tell me what you feel like eating. I'll keep to your diet, allergies and budget.");
    }
  } catch {
    localStorage.removeItem("twiggy_token");
    token = null;
  }
}
if (token) start();
