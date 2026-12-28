const $ = id => document.getElementById(id);

// The approval card. It follows the real gate's rules: nothing is sent without a yes, and an
// approval works once. The task and the reply come from a recorded run.
const demo = $("demo"), card = demo.querySelector(".card");

function show(state, badge, phone, html) {
  demo.dataset.state = state;
  $("stamp").textContent = badge;
  $("phone").textContent = phone;
  $("sent").textContent = state === "used" ? "1" : "0";
  $("foot").textContent = { pending: "Nothing has changed yet.", used: "Changed once.", rejected: "Nothing changed." }[state];
  $("msg").innerHTML = html;
  $("approve").disabled = $("reject").disabled = state !== "pending";
  $("acts").hidden = state === "pending";
  $("reuse").hidden = state !== "used";
}

$("approve").onclick = () => {
  show("used", "Approved", "555-0144", "<b>Claude</b>Umbrella Ltd’s phone number is now 555-0144 (it was 555-0133).");
  $("reuse").focus({ preventScroll: true });
};
$("reject").onclick = () => {
  show("rejected", "Rejected", "555-0133", "<b>Nothing changed.</b>The number on file is still 555-0133.");
  $("again").focus({ preventScroll: true });
};
$("reuse").onclick = () => {
  $("msg").innerHTML = '<b class="no">Refused</b>That approval was already used. Each one works only once.';
  card.classList.remove("shake");
  void card.offsetWidth;
  card.classList.add("shake");
};
$("again").onclick = () => {
  card.classList.remove("shake");
  show("pending", "Waiting for you", "555-0133", "Your turn. Approve it or reject it, and watch the record.");
  $("approve").focus({ preventScroll: true });
};

// Reeded glass: paint soft light once, then redraw it as narrow strips that each squeeze in a wider
// slice, the way ribbed glass bends what is behind it.
function glass(canvas) {
  const w = canvas.width = Math.round(canvas.clientWidth), h = canvas.height = Math.round(canvas.clientHeight);
  if (!w || !h) return;
  const light = Object.assign(document.createElement("canvas"), { width: w, height: h }), l = light.getContext("2d");
  const base = l.createLinearGradient(0, 0, w * .55, h);
  [[0, "#070b1c"], [.42, "#14307f"], [.74, "#5f8df0"], [1, "#dbe6fb"]].forEach(([at, c]) => base.addColorStop(at, c));
  l.fillStyle = base;
  l.fillRect(0, 0, w, h);
  [[.86, .1, .5, "#ff6a35"], [.7, .34, .34, "#ffc3a1"], [.98, .62, .42, "#2546c4"], [.1, .95, .4, "#0b1540"]].forEach(([x, y, r, c]) => {
    const R = r * Math.max(w, h * 1.4), spot = l.createRadialGradient(x * w, y * h, 0, x * w, y * h, R);
    spot.addColorStop(0, c);
    spot.addColorStop(1, c + "00");
    l.fillStyle = spot;
    l.fillRect(0, 0, w, h);
  });
  const g = canvas.getContext("2d"), reed = Math.max(26, w / 34), wide = reed * 5;
  for (let x = 0; x < w; x += reed) {
    const from = Math.min(Math.max(x + reed / 2 - wide / 2, 0), w - wide);
    g.drawImage(light, from, 0, wide, h, x, 0, reed + 1, h);
    const edge = g.createLinearGradient(x, 0, x + reed, 0);
    edge.addColorStop(0, "#ffffff2e");
    edge.addColorStop(.25, "#ffffff00");
    edge.addColorStop(1, "#050a2038");
    g.fillStyle = edge;
    g.fillRect(x, 0, reed, h);
  }
}
new ResizeObserver(entries => entries.forEach(e => glass(e.target))).observe(document.querySelector(".glass"));

// The IRCTC concept never pretends to book anything.
const ask = $("mini-q"), buttons = $("mini-btns"), first = buttons.innerHTML;
function answer(text) {
  ask.className = "long";
  ask.textContent = text;
  buttons.innerHTML = '<button type="button">Ask again</button>';
  buttons.firstChild.focus({ preventScroll: true });
}
buttons.onclick = e => {
  if (e.target.id === "c-yes") answer("This is where it would book. It can’t, because this is a concept and nobody has given us permission.");
  else if (e.target.id === "c-no") answer("Then nothing happens. That’s the whole idea.");
  else if (e.target.tagName === "BUTTON") {
    ask.className = "";
    ask.textContent = "Book this?";
    buttons.innerHTML = first;
    buttons.firstChild.focus({ preventScroll: true });
  }
};
ask.setAttribute("role", "status");

// Two copies of the strip, so it loops without a jump.
$("wall").innerHTML = [0, 1].map(() => Array.from({ length: 12 }, (_, i) =>
  `<img src="assets/real/wall-${String(i + 1).padStart(2, "0")}.jpg" width="640" height="400" alt="">`).join("")).join("");

// Benchmark bars. Same numbers as the table and benchmarks/invoiceninja_scorecard.md.
const NAMES = ["tested-mcp", "No approval step", "Using a browser"];
const CHARTS = [
  ["AI cost per task", [.021, .065, .110], v => "$" + v.toFixed(3)],
  ["Typical time per task", [4.5, 5.2, 8.2], v => v.toFixed(1) + " s"],
  ["Tokens per task", [15385, 51040, 79671], v => v.toLocaleString("en-US")],
];
$("charts").innerHTML = CHARTS.map(([title, values, format]) => `<div class="chart"><h3>${title}</h3>${values.map((v, i) =>
  `<div class="bar${i ? "" : " own"}"><p><span>${NAMES[i]}</span><span>${format(v)}</span></p><i style="--w:${v / Math.max(...values) * 100}%"></i></div>`).join("")}</div>`).join("");

$("copy").onclick = async e => {
  try {
    await navigator.clipboard.writeText($("cmd").textContent);
    e.target.textContent = "Copied";
  } catch {
    getSelection().selectAllChildren($("cmd"));
    e.target.textContent = "Selected";
  }
  setTimeout(() => { e.target.textContent = "Copy"; }, 1800);
};
