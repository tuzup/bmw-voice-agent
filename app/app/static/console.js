// Agent console: polls the handover queue and shows one handover in full.
// All values are inserted with textContent (no innerHTML with data), so caller text can't inject HTML.

const $ = (id) => document.getElementById(id);
const PRIORITY_LABEL = { P1: "P1 urgent", P2: "P2 sensitive", P3: "P3 standard" };
let selected = null;
let lastQueue = "";  // redraw only when something changed, so clicks aren't lost mid-redraw

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

function badge(priority) { return el("span", "badge " + priority, PRIORITY_LABEL[priority] || priority); }

async function refreshQueue() {
  const r = await fetch("/api/handovers");
  if (!r.ok) return;
  const { handovers } = await r.json();
  const key = JSON.stringify(handovers) + selected;
  if (key === lastQueue) return;
  lastQueue = key;
  $("count").textContent = `(${handovers.length})`;
  $("clearBtn").disabled = !handovers.length;
  const ul = $("queue");
  ul.replaceChildren();
  if (!handovers.length) ul.appendChild(el("li", "muted", "No handovers yet."));
  for (const h of handovers) {
    const button = el("button", h.handover_id === selected ? "active" : "");
    const top = el("span", "top");
    top.append(badge(h.priority), el("span", "muted", h.created.slice(11, 16)));
    const who = h.verified_customer ? h.verified_customer.name : "not verified";
    button.append(top, el("b", "", h.reason), el("span", "muted", `${h.handover_id} · ${who}`));
    button.onclick = () => { selected = h.handover_id; showDetail(); refreshQueue(); };
    const li = el("li");
    li.append(button);
    ul.appendChild(li);
  }
}

const label = (key) => key.charAt(0).toUpperCase() + key.slice(1).replaceAll("_", " ");

// Tool data as label/value rows; nested objects and lists (e.g. charging sessions) nest.
function value(v) {
  const dd = el("dd");
  if (Array.isArray(v) && v.length && typeof v[0] === "object") dd.append(...v.map(rows));
  else if (v && typeof v === "object" && !Array.isArray(v)) dd.append(rows(v));
  else dd.textContent = Array.isArray(v) ? v.join(", ") || "–" : String(v ?? "–");
  return dd;
}

function rows(data) {
  const dl = el("dl");
  for (const [key, v] of Object.entries(data)) dl.append(el("dt", "", label(key)), value(v));
  return dl;
}

const inline = (data) => Object.entries(data)
  .map(([key, v]) => `${key}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join(", ");

function block(title, content, cls) {
  const div = el("div", cls);
  div.append(el("h3", "", title), typeof content === "string" ? el("p", "", content || "–") : content);
  return div;
}

// Resolved handovers leave the queue; the backend keeps them.
async function resolve(url) {
  const r = await fetch(url, { method: "POST" });
  if (!r.ok) return;
  selected = null;
  $("detail").replaceChildren(el("p", "muted", "Select a handover."));
  refreshQueue();
}

async function showDetail() {
  const h = await (await fetch(`/api/handovers/${selected}`)).json();
  const d = $("detail");
  const head = el("div", "detail-head");
  head.append(el("h2", "", h.handover_id), badge(h.priority), el("span", "muted", h.reason));
  const done = el("button", "plain done", "Mark resolved");
  done.onclick = () => resolve(`/api/handovers/${h.handover_id}/resolve`);
  head.append(done);
  d.replaceChildren(head);
  if (h.forced_by) d.append(el("p", "forced", `Automatic handover by the system: ${h.forced_by}`));
  d.append(block("Summary", h.summary));

  const pair = el("div", "pair");
  pair.append(block("Customer ask", h.customer_ask, "box"),
              block("Suggested next step", h.suggested_next_step, "box next"));
  d.append(pair);

  const c = h.verified_customer;
  d.append(block("Verified customer", c ? rows({ "Name": c.name, "Customer ID": c.customer_id, "Order": c.order_no,
                                                "VIN (last 6)": c.vin_last6 }) : "Not verified", "box"));
  if (!h.facts.length) d.append(block("Facts found", "None"));
  for (const f of h.facts) d.append(block(`Facts found · ${f.source}`, rows(f.data), "box"));

  const ol = el("ol", "actions");
  for (const a of h.actions_taken) {
    const li = el("li");
    li.append(el("b", "", a.action), ` ${inline(a.args)} → ${inline(a.result)}`);
    ol.append(li);
  }
  d.append(block("Actions taken", h.actions_taken.length ? ol : "None"));

  const t = el("div", "transcript");
  for (const line of h.transcript) t.append(el("div", "line " + line.role, line.text));
  d.append(block("Transcript", t));
}

$("clearBtn").onclick = () => {
  if (confirm("Mark all waiting handovers as resolved?")) resolve("/api/handovers/resolve-all");
};

refreshQueue();
setInterval(refreshQueue, 3000);
