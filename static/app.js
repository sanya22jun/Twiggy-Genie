const ALLERGENS = ["gluten", "tree_nut", "peanut", "soy", "dairy", "egg", "shellfish"];
const DIETS = { veg: "🥦 Vegetarian", jain: "🌿 Jain", eggetarian: "🥚 Eggetarian", nonveg: "🍗 Non-veg" };
const STEPS = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
const STATUS_TEXT = {
  PLACED: "Order placed",
  ACCEPTED: "Restaurant accepted your order",
  PREPARING: "Your food is being prepared",
  OUT_FOR_DELIVERY: "Out for delivery",
  DELIVERED: "Delivered. Enjoy your meal!",
  CANCELLED: "Order cancelled",
};
const STATUS_ICON = { ACCEPTED: "✅", PREPARING: "👩‍🍳", OUT_FOR_DELIVERY: "🛵", DELIVERED: "🎉", CANCELLED: "✖️" };
const TOOL_ICON = {
  search_restaurants: "🔎", get_menu: "📋", add_to_cart: "➕", view_cart: "🛒", preview_order: "🧾",
  place_order: "✅", track_order: "📍", cancel_order: "✖️", get_suggestions: "✨",
};
const DEMO = { email: "demo@twiggy.app", password: "Twiggy@2026" };

const $ = (id) => document.getElementById(id);
let token = localStorage.getItem("twiggy_token");
let me = null;
let sessionId = crypto.randomUUID();
let authMode = "login";
const tracked = new Set();

async function api(path, opts = {}) {
  const res = await fetch(path, {
    ...opts,
    headers: { "content-type": "application/json", ...(token ? { authorization: `Bearer ${token}` } : {}) },
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : res.statusText);
  return data;
}

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
}

function bg(node, url) {
  node.style.backgroundImage = `url("${url}")`;
  return node;
}

// minimal markdown: escape, then **bold**
function rich(text) {
  const safe = text.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  return safe.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
}

function scrollDown() {
  $("log").scrollTop = $("log").scrollHeight;
}

// ---- auth ----

bg($("authHero"), photo("hero", 1600));

function setMode(mode) {
  authMode = mode;
  for (const b of document.querySelectorAll(".tabs button")) b.classList.toggle("active", b.dataset.mode === mode);
  $("authTitle").textContent = mode === "login" ? "Welcome back" : "Create your account";
  $("authSub").textContent = mode === "login" ? "Log in to order with Genie." : "Takes 10 seconds. Set your diet and allergies next.";
  $("authSubmit").textContent = mode === "login" ? "Log in" : "Sign up";
  $("authErr").textContent = "";
}
for (const b of document.querySelectorAll(".tabs button")) b.onclick = () => setMode(b.dataset.mode);

async function authenticate(kind, body) {
  const { token: t } = await api(`/api/auth/${kind}`, { method: "POST", body: JSON.stringify(body) });
  token = t;
  localStorage.setItem("twiggy_token", t);
  await start();
}

$("authForm").onsubmit = async (e) => {
  e.preventDefault();
  try {
    await authenticate(authMode, { email: $("email").value, password: $("password").value });
  } catch (err) {
    $("authErr").textContent = err.message;
  }
};

$("demoBtn").onclick = async () => {
  try {
    await authenticate("login", DEMO);
  } catch {
    // the demo user is recreated after each deploy
    const profile = { name: "Demo", city: "Bengaluru", address: "Indiranagar, Bengaluru", diet: "veg", allergens: ["peanut"], budget: 800 };
    await authenticate("signup", { ...DEMO, profile }).catch((err) => { $("authErr").textContent = err.message; });
  }
};

// ---- profile drawer ----

for (const a of ALLERGENS) {
  const lbl = el("label");
  const box = el("input");
  box.type = "checkbox";
  box.value = a;
  lbl.append(box, a.replace("_", " "));
  $("allergenChips").append(lbl);
}

function openDrawer(open) {
  $("drawer").classList.toggle("open", open);
  $("scrim").classList.toggle("hidden", !open);
}
$("profileBtn").onclick = () => openDrawer(true);
$("drawerClose").onclick = () => openDrawer(false);
$("scrim").onclick = () => openDrawer(false);

function fillProfile(u) {
  me = u;
  const f = $("profileForm");
  for (const k of ["name", "city", "address", "diet", "budget"]) f[k].value = u[k] ?? "";
  for (const box of $("allergenChips").querySelectorAll("input")) box.checked = u.allergens.includes(box.value);
  $("cityPill").textContent = `📍 ${u.city}`;
  $("dietPill").textContent = DIETS[u.diet] + (u.allergens.length ? ` · no ${u.allergens.join(", ").replaceAll("_", " ")}` : "");
  $("budgetPill").textContent = `💰 ₹${u.budget}`;
  $("profileBtn").textContent = (u.name || u.email || "?").trim()[0].toUpperCase();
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
    $("profileMsg").textContent = "Saved ✓";
    renderWelcome().catch(() => {});
    loadGroupRestaurants().catch(() => {});
  } catch (err) {
    $("profileMsg").textContent = err.message;
  }
};

$("logout").onclick = async () => {
  await api("/api/auth/logout", { method: "POST" }).catch(() => {});
  localStorage.removeItem("twiggy_token");
  location.reload();
};

// ---- welcome banner and suggestions ----

function greeting() {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}

function foodCard({ img, badge, usual, name, meta, onClick }) {
  const card = el("button", "food-card");
  const top = bg(el("div", "img"), img);
  if (badge) top.append(el("span", `badge${usual ? " usual" : ""}`, badge));
  const body = el("div", "body");
  body.append(el("div", "name", name), el("div", "meta", meta));
  card.append(top, body);
  card.onclick = onClick;
  return card;
}

async function renderWelcome() {
  const s = await api("/api/suggestions");
  let box = $("welcome");
  if (!box) {
    box = el("div");
    box.id = "welcome";
    $("log").prepend(box);
  }
  box.replaceChildren();

  const hero = bg(el("div", "welcome"), photo("banner", 1200));
  const first = (me.name || "").split(" ")[0];
  hero.append(
    el("h2", "", `${greeting()}${first ? ", " + first : ""} 👋`),
    el("p", "", s.usual ? `Your usual from ${s.usual.restaurant} again, or something new?` : "What are you craving? Ask in English or Hinglish."),
  );
  const tags = el("div", "tags");
  tags.append(el("span", "tag", `🕒 ${s.meal_slot}`));
  if (s.weather) tags.append(el("span", "tag", `${s.weather.raining ? "🌧️" : "🌤️"} ${Math.round(s.weather.temp_c)}°C in ${me.city}`));
  tags.append(el("span", "tag", "🛡️ allergen-safe picks"));
  hero.append(tags);
  box.append(hero);

  const row = el("div", "suggest-row");
  if (s.usual) {
    const items = s.usual.items.map((i) => `${i.qty}× ${i.name}`).join(", ");
    row.append(foodCard({
      img: dishPhoto(s.usual.items[0].name, s.usual.cuisine, 400), badge: "★ Your usual", usual: true, name: s.usual.restaurant, meta: items,
      onClick: () => ask("Order my usual"),
    }));
  }
  for (const p of s.picks) {
    row.append(foodCard({
      img: dishPhoto(p.dish, p.cuisine, 400), badge: `₹${p.price}`, name: p.dish, meta: `${p.restaurant} · ★ ${p.rating}`,
      onClick: () => ask(`I'd like ${p.dish} from ${p.restaurant}`),
    }));
  }
  if (row.children.length) box.append(el("div", "section-title", `Suggested for ${s.meal_slot}`), row);
  box.append(el("div", "muted reason", s.reason));
}

// ---- cart, tracker, orders ----

function renderCart(c) {
  const box = $("cart");
  box.replaceChildren();
  const count = c ? c.items.reduce((n, i) => n + i.qty, 0) : 0;
  $("cartCount").textContent = count ? `${count} item${count > 1 ? "s" : ""}` : "";
  if (!c || !c.items.length) {
    const e = el("div", "empty");
    e.append(el("span", "big", "🛒"), "Your cart is empty. Ask Genie for something tasty.");
    box.append(e);
    return;
  }
  const hero = bg(el("div", "cart-hero"), dishPhoto(c.items[0].name, c.restaurant.cuisine, 700));
  hero.append(el("span", "", c.restaurant.name));
  box.append(hero);
  for (const i of c.items) {
    const row = el("div", "cart-item");
    const name = el("div", "name");
    name.append(el("span", `dot ${i.veg_type}`), i.name);
    const step = el("div", "stepper");
    const minus = el("button", "", "−");
    const plus = el("button", "", "+");
    minus.onclick = () => setQty(i.dish_id, i.qty - 1);
    plus.onclick = () => setQty(i.dish_id, i.qty + 1);
    step.append(minus, el("span", "", i.qty), plus);
    row.append(name, step, el("div", "price", `₹${i.price} each`), el("div", "price", `₹${i.line_total}`));
    box.append(row);
  }
  const sum = el("div");
  sum.style.marginTop = "10px";
  for (const [k, v, cls] of [["Subtotal", c.subtotal], ["Delivery", c.delivery_fee], ["Total", c.total, "total"]]) {
    const l = el("div", `line ${cls || ""}`);
    l.append(el("span", "", k), el("span", "", `₹${v}`));
    sum.append(l);
  }
  const eta = el("div", "muted", `🛵 Arrives in about ${c.eta_minutes} min`);
  eta.style.margin = "6px 0 12px";
  const go = el("button", "btn primary block", "Review order with Genie");
  go.onclick = () => ask("Preview my cart");
  box.append(sum, eta, go);
}

async function setQty(dishId, qty) {
  try {
    renderCart(await api("/api/cart", { method: "POST", body: JSON.stringify({ dish_id: dishId, quantity: qty, set_quantity: true }) }));
  } catch (e) {
    addSys(e.message, "warn");
  }
}

function renderTracker(o) {
  const box = $("tracker");
  if (!o || ["DELIVERED", "CANCELLED"].includes(o.status)) {
    box.classList.add("hidden");
    return;
  }
  box.classList.remove("hidden");
  box.replaceChildren();
  const top = el("div", "top");
  const info = el("div");
  info.append(el("div", "muted", `Live order · ${o.order_id}`), el("strong", "", o.restaurant_name));
  const eta = el("div", "eta");
  eta.append(el("b", "", `${o.eta_minutes_remaining}`), el("span", "muted", "min"));
  top.append(bg(el("div", "thumb"), dishPhoto(o.items[0] && o.items[0].name, o.restaurant_cuisine, 200)), info, eta);
  const steps = el("div", "steps");
  const at = STEPS.indexOf(o.status);
  STEPS.forEach((_, i) => steps.append(el("div", i < at ? "on" : i === at ? "on now" : "")));
  box.append(top, steps, el("div", "status", `${STATUS_ICON[o.status] || "🧾"} ${STATUS_TEXT[o.status]}`));
  if (["PLACED", "ACCEPTED"].includes(o.status)) {
    const cancel = el("button", "btn ghost small block", "Cancel order");
    cancel.onclick = async () => {
      try {
        renderTracker(await api(`/api/orders/${o.order_id}/cancel`, { method: "POST" }));
        addSys(`Order ${o.order_id} cancelled`, "warn");
        renderOrders();
      } catch (e) { addSys(e.message, "warn"); }
    };
    box.append(cancel);
  }
}

async function renderOrders() {
  const list = await api("/api/orders");
  const box = $("orders");
  box.replaceChildren();
  if (!list.length) { box.textContent = "No orders yet"; renderTracker(null); return; }
  renderTracker(list.find((o) => !["DELIVERED", "CANCELLED"].includes(o.status)));
  for (const o of list.slice(0, 5)) {
    const r = el("div", "order-row");
    const info = el("div", "info");
    info.append(el("strong", "", o.restaurant_name), el("span", "muted", `₹${o.total} · ${o.items.map((i) => i.name).join(", ")}`));
    r.append(bg(el("div", "thumb"), dishPhoto(o.items[0] && o.items[0].name, o.restaurant_cuisine, 200)), info,
             el("span", `status-badge ${o.status}`, o.status.replaceAll("_", " ").toLowerCase()));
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
    if (!first) addSys(`${STATUS_ICON[o.status] || ""} ${STATUS_TEXT[o.status]} · ${o.order_id}`);
    first = false;
    renderOrders();
    if (["DELIVERED", "CANCELLED"].includes(o.status)) es.close();
  };
}

// ---- chat ----

function addRow(who) {
  const row = el("div", `msg-row ${who}`);
  if (who === "bot") row.append(el("div", "bot-avatar", "🧞"));
  const bubble = el("div", `msg ${who}`);
  row.append(bubble);
  $("log").append(row);
  scrollDown();
  return { row, bubble };
}

function addMsg(who, text) {
  const { bubble } = addRow(who);
  bubble.innerHTML = rich(text);
  return bubble;
}

function addSys(text, kind) {
  $("log").append(el("div", `sys ${kind || ""}`, text));
  scrollDown();
}

function addTool(trace, ev) {
  const n = el("details", "tool");
  const args = Object.entries(ev.args).map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(", ");
  const s = el("summary");
  s.append(`${TOOL_ICON[ev.name] || "🔧"} ${ev.name}(${args.length > 60 ? args.slice(0, 60) + "…" : args}) `);
  const pre = el("pre", "", JSON.stringify(ev.args, null, 2));
  n.append(s, pre);
  trace.append(n);
  scrollDown();
  return s;
}

function addPreviewCard(p) {
  for (const old of document.querySelectorAll(".order-card")) old.classList.add("done");
  const card = el("div", "order-card");
  const hero = bg(el("div", "hero"), dishPhoto(p.items[0].name, p.restaurant.cuisine, 800));
  const cap = el("div");
  cap.append(el("strong", "", p.restaurant.name), el("span", "", `🛵 ~${p.eta_minutes} min · to ${p.deliver_to}`));
  hero.append(cap);
  const lines = el("div", "lines");
  for (const i of p.items) {
    const l = el("div", "line");
    const n = el("span");
    n.append(el("span", `dot ${i.veg_type}`), ` ${i.qty} × ${i.name}`);
    l.append(n, el("span", "", `₹${i.line_total}`));
    lines.append(l);
  }
  for (const [k, v, cls] of [["Delivery", p.delivery_fee], ["Total", p.total, "total"]]) {
    const l = el("div", `line ${cls || ""}`);
    l.append(el("span", "", k), el("span", "", `₹${v}`));
    lines.append(l);
  }
  card.append(hero, lines);
  const flags = el("div", "flags");
  if (p.over_budget) flags.append(el("span", "flag", `Over your ₹${p.budget} budget`));
  if (p.total > 2000) flags.append(el("span", "flag", "Above ₹2000"));
  if (p.requires_high_value_ack) flags.append(el("span", "flag", "Needs a second confirmation"));
  if (flags.children.length) card.append(flags);
  const actions = el("div", "actions");
  const yes = el("button", "btn primary", "Place order");
  const edit = el("button", "btn ghost", "Make changes");
  yes.onclick = () => ask("yes");
  edit.onclick = () => { $("input").placeholder = "e.g. make it two, or swap for something less spicy"; $("input").focus(); };
  actions.append(yes, edit);
  card.append(actions);
  $("log").append(card);
  scrollDown();
}

async function send(text) {
  addMsg("user", text);
  const trace = el("div", "trace");
  $("log").append(trace);
  const { row: typingRow, bubble: typing } = addRow("bot");
  typing.classList.add("typing");
  typing.innerHTML = "<i></i><i></i><i></i>";
  let bot = null;
  let botText = "";
  let current = null;

  const ensureBot = () => {
    if (!bot) {
      typingRow.remove();
      bot = addRow("bot").bubble;
    }
    return bot;
  };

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
    for (const part of parts) {
      if (!part.startsWith("data: ")) continue;
      const ev = JSON.parse(part.slice(6));
      if (ev.type === "text") {
        if (ev.summary) continue; // shown as the order card instead
        botText += ev.delta;
        ensureBot().innerHTML = rich(botText);
      } else if (ev.type === "tool_call") {
        current = addTool(trace, ev);
      } else if (ev.type === "tool_result" && current) {
        current.append(el("span", ev.ok ? "ok" : "bad", `${ev.ok ? "✓" : "✗"} ${ev.summary}`));
      } else if (ev.type === "cart") {
        renderCart(ev.cart);
      } else if (ev.type === "preview") {
        addPreviewCard(ev.preview);
      } else if (ev.type === "order") {
        for (const old of document.querySelectorAll(".order-card")) old.classList.add("done");
        track(ev.order.order_id);
        renderOrders();
        renderWelcome().catch(() => {});
      } else if (ev.type === "error") {
        ensureBot().textContent = ev.message;
      } else if (ev.type === "done") {
        speak(botText);
      }
      scrollDown();
    }
  }
  if (!bot) typingRow.remove();
  if (!trace.children.length) trace.remove();
}

function ask(text) {
  if (document.body.dataset.busy) return;
  document.body.dataset.busy = "1";
  send(text)
    .catch((err) => addSys(err.message, "warn"))
    .finally(() => { delete document.body.dataset.busy; });
}

$("sendForm").onsubmit = (e) => {
  e.preventDefault();
  const text = $("input").value.trim();
  if (!text) return;
  $("input").value = "";
  ask(text);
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
  const u = new SpeechSynthesisUtterance(text.replaceAll("**", ""));
  u.lang = "en-IN";
  speechSynthesis.speak(u);
}

const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
if (!Recognition) $("mic").classList.add("hidden");
$("mic").onclick = () => {
  const r = new Recognition();
  r.lang = "en-IN";
  setVoice(true);
  $("mic").textContent = "⏺";
  r.onresult = (e) => ask(e.results[0][0].transcript);
  r.onend = () => { $("mic").textContent = "🎤"; };
  r.start();
};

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

function resetGroup() {
  localStorage.removeItem("twiggy_group");
  groupCode = null;
  clearInterval(groupTimer);
  groupTimer = null;
  $("groupLive").classList.add("hidden");
  $("groupStart").classList.remove("hidden");
}

async function showGroup() {
  if (!groupCode) return;
  let g;
  try {
    g = await api(`/api/groups/${groupCode}`);
  } catch {
    resetGroup();
    return;
  }
  if (g.status !== "OPEN") { resetGroup(); return; }
  $("groupStart").classList.add("hidden");
  $("groupLive").classList.remove("hidden");
  $("groupLink").value = `${location.origin}/g/${groupCode}`;
  const box = $("groupItems");
  box.replaceChildren(el("strong", "", `🍽️ ${g.restaurant.name}`));
  if (!g.items.length) box.append(el("div", "muted", "Waiting for friends to add dishes…"));
  for (const i of g.items) {
    const r = el("div");
    r.append(el("span", "member", i.member), ` · ${i.qty} × ${i.name}`);
    box.append(r);
  }
  if (g.items.length) box.append(el("strong", "", `Subtotal ₹${g.subtotal}`));
  if (!groupTimer) groupTimer = setInterval(showGroup, 3000);
}

$("groupCreate").onclick = async () => {
  try {
    const g = await api("/api/groups", { method: "POST", body: JSON.stringify({ restaurant_id: $("groupRestaurant").value }) });
    groupCode = g.code;
    localStorage.setItem("twiggy_group", groupCode);
    await showGroup();
  } catch (e) { addSys(e.message, "warn"); }
};

$("groupCopy").onclick = () => {
  navigator.clipboard.writeText($("groupLink").value);
  $("groupCopy").textContent = "Copied ✓";
  setTimeout(() => { $("groupCopy").textContent = "Copy"; }, 1500);
};

$("groupCheckout").onclick = async () => {
  try {
    const { cart, skipped } = await api(`/api/groups/${groupCode}/checkout`, { method: "POST" });
    renderCart(cart);
    for (const s of skipped) addSys(`Skipped ${s.member}'s ${s.dish}: ${s.reason}`, "warn");
    resetGroup();
    ask("Preview my cart, it's our group order");
  } catch (e) { addSys(e.message, "warn"); }
};

// ---- boot ----

async function start() {
  try {
    fillProfile(await api("/api/me"));
  } catch {
    localStorage.removeItem("twiggy_token");
    token = null;
    return;
  }
  $("auth").classList.add("hidden");
  $("app").classList.remove("hidden");
  renderCart(await api("/api/cart"));
  renderOrders().catch(() => {});
  renderWelcome().catch(() => {});
  loadGroupRestaurants().catch(() => {});
  showGroup();
}
if (token) start();
