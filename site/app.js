const $ = id => document.getElementById(id);

// The approval ticket. It follows the real gate's rules: nothing is sent without a yes, and a
// token works once. The task, the reply and the error text are the project's own.
const demo = $("demo"), ticket = demo.querySelector(".ticket");

function show(state, stamp, phone, html) {
  demo.dataset.state = state;
  $("stamp").textContent = stamp;
  $("phone").textContent = phone;
  $("foot").textContent = { pending: "Nothing has been sent yet.", used: "Sent once.", rejected: "Never sent." }[state];
  $("phone").classList.toggle("changed", state === "used");
  $("msg").innerHTML = html;
  $("approve").disabled = $("reject").disabled = state !== "pending";
  $("acts").hidden = state === "pending";
  $("reuse").hidden = state !== "used";
}

$("approve").onclick = () => {
  show("used", "Used", "555-0144", "<b>Claude replied</b>Umbrella Ltd’s phone number is now 555-0144 (it was 555-0133).");
  $("reuse").focus({ preventScroll: true });
};
$("reject").onclick = () => {
  show("rejected", "Rejected", "555-0133", "<b>Nothing was sent.</b>The number on file is still 555-0133.");
  $("again").focus({ preventScroll: true });
};
$("reuse").onclick = () => {
  $("msg").innerHTML = '<b class="no">Refused</b>This token was already used or never issued.';
  ticket.classList.remove("shake");
  void ticket.offsetWidth;
  ticket.classList.add("shake");
};
$("again").onclick = () => {
  ticket.classList.remove("shake");
  show("pending", "", "555-0133", "Tear off the stub to approve, or reject it.");
  $("approve").focus({ preventScroll: true });
};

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
const NAMES = ["tested-mcp", "Ungated client", "Browser agent"];
const CHARTS = [
  ["Agent cost per task", [.021, .065, .110], v => "$" + v.toFixed(3)],
  ["Median time per task", [4.5, 5.2, 8.2], v => v.toFixed(1) + " s"],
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
