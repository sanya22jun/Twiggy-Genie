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
$("logout").onclick = async () => {
  await api("/api/auth/logout", { method: "POST" }).catch(() => {});
  localStorage.removeItem("twiggy_token");
  location.reload();
};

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
    renderSuggestions().catch(() => {});
    loadGroupRestaurants().catch(() => {});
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

const STATUS_TEXT = {
  ACCEPTED: "✅ Restaurant accepted your order",
  PREPARING: "👩‍🍳 Your food is being prepared",
  OUT_FOR_DELIVERY: "🛵 Out for delivery",
  DELIVERED: "🎉 Delivered. Enjoy your meal!",
  CANCELLED: "Order cancelled",
};

function track(orderId) {
  if (tracked.has(orderId)) return;
  tracked.add(orderId);
  const es = new EventSource(`/api/orders/${orderId}/stream?token=${encodeURIComponent(token)}`);
  let first = true;
  es.onmessage = (e) => {
    const o = JSON.parse(e.data);
    if (!first) addMsg("sys", `${STATUS_TEXT[o.status] || o.status} (${o.order_id})`);
    first = false;
    renderOrders();
    if (["DELIVERED", "CANCELLED"].includes(o.status)) es.close();
  };
}

// ---- chat ----

function addTool(ev) {
  const n = el("div", "tool");
  const d = el("details");
  const args = Object.entries(ev.args).map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(", ");
  d.append(el("summary", "", `🔧 ${ev.name}(${args.length > 70 ? args.slice(0, 70) + "…" : args})`),
           el("div", "", JSON.stringify(ev.args, null, 1)));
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
        renderSuggestions().catch(() => {});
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
function setVoice(on) {
  voiceOn = on;
  $("speaker").textContent = on ? "🔊" : "🔇";
  if (!on && window.speechSynthesis) speechSynthesis.cancel();
}
$("speaker").onclick = () => setVoice(!voiceOn);
if (!window.speechSynthesis) $("speaker").classList.add("hidden");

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
  setVoice(true);
  $("mic").textContent = "…";
  r.onresult = (e) => {
    const text = e.results[0][0].transcript;
    send(text).catch((err) => addMsg("sys", err.message));
  };
  r.onend = () => { $("mic").textContent = "🎤"; };
  r.start();
};

// ---- suggestions and usual ----

function ask(text) {
  send(text).catch((err) => addMsg("sys", err.message));
}

async function renderSuggestions() {
  const s = await api("/api/suggestions");
  const w = s.weather ? ` · ${Math.round(s.weather.temp_c)}°C${s.weather.raining ? ", raining" : ""}` : "";
  $("suggestReason").textContent = s.reason + w;
  $("usual").replaceChildren();
  if (s.usual) {
    const items = s.usual.items.map((i) => `${i.qty}× ${i.name}`).join(", ");
    $("usual").append(el("div", "", `Your usual from ${s.usual.restaurant}: ${items}`));
    const b = el("button", "chip", "Order my usual");
    b.style.marginTop = "6px";
    b.onclick = () => ask("Order my usual");
    $("usual").append(b);
  }
  $("suggestChips").replaceChildren();
  for (const p of s.picks) {
    const c = el("button", "chip", `${p.dish} · ₹${p.price}`);
    c.title = `${p.restaurant} (${p.cuisine})`;
    c.onclick = () => ask(`I'd like ${p.dish} from ${p.restaurant}`);
    $("suggestChips").append(c);
  }
  return s;
}

// ---- group order ----

let groupCode = localStorage.getItem("twiggy_group");
let groupTimer = null;

async function loadGroupRestaurants() {
  const { restaurants } = await api("/api/restaurants?limit=25");
  $("groupRestaurant").replaceChildren(...restaurants.filter((r) => r.is_open).map((r) => {
    const o = el("option", "", `${r.name} · ${r.cuisine}`);
    o.value = r.id;
    return o;
  }));
}

async function showGroup() {
  if (!groupCode) return;
  let g;
  try {
    g = await api(`/api/groups/${groupCode}`);
  } catch {
    localStorage.removeItem("twiggy_group");
    groupCode = null;
    return;
  }
  if (g.status !== "OPEN") {
    localStorage.removeItem("twiggy_group");
    groupCode = null;
    clearInterval(groupTimer);
    $("groupLive").classList.add("hidden");
    $("groupStart").classList.remove("hidden");
    return;
  }
  $("groupStart").classList.add("hidden");
  $("groupLive").classList.remove("hidden");
  $("groupLink").value = `${location.origin}/g/${groupCode}`;
  const box = $("groupItems");
  box.replaceChildren(el("div", "", g.restaurant.name));
  if (!g.items.length) box.append(el("div", "", "Waiting for friends…"));
  for (const i of g.items) box.append(el("div", "", `${i.member}: ${i.qty} × ${i.name}`));
  if (g.items.length) box.append(el("strong", "", `Subtotal ₹${g.subtotal}`));
  if (!groupTimer) groupTimer = setInterval(showGroup, 3000);
}

$("groupCreate").onclick = async () => {
  try {
    const g = await api("/api/groups", { method: "POST", body: JSON.stringify({ restaurant_id: $("groupRestaurant").value }) });
    groupCode = g.code;
    localStorage.setItem("twiggy_group", groupCode);
    await showGroup();
  } catch (e) { addMsg("sys", e.message); }
};

$("groupCopy").onclick = () => {
  navigator.clipboard.writeText($("groupLink").value);
  $("groupCopy").textContent = "Copied";
  setTimeout(() => { $("groupCopy").textContent = "Copy"; }, 1500);
};

$("groupCheckout").onclick = async () => {
  try {
    const { cart, skipped } = await api(`/api/groups/${groupCode}/checkout`, { method: "POST" });
    renderCart(cart);
    for (const s of skipped) addMsg("sys", `Skipped ${s.member}'s ${s.dish}: ${s.reason}`);
    await showGroup();
    ask("Preview my cart, it's our group order");
  } catch (e) { addMsg("sys", e.message); }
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
    const s = await renderSuggestions().catch(() => null);
    loadGroupRestaurants().catch(() => {});
    showGroup();
    if (!$("log").children.length) {
      const hello = s && s.usual
        ? `Hi! Your usual from ${s.usual.restaurant} again, or something new? `
        : "Hi! Tell me what you feel like eating. ";
      addMsg("bot", hello + "I'll keep to your diet, allergies and budget. Hinglish works too.");
    }
  } catch {
    localStorage.removeItem("twiggy_token");
    token = null;
  }
}
if (token) start();
