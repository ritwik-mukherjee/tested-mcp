const $ = (s) => document.querySelector(s);
const main = $("#main");
const limit = Number(new URLSearchParams(location.search).get("limit") || 0); // Seconds before it gives up on you.
let token = "", step = 1, timer, form = {};
const esc = (v) => String(v).replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`);

async function api(path, body) {
  const r = await fetch("/portal/api" + path, {
    method: body ? "POST" : "GET",
    headers: { "Content-Type": "application/json", ...(token && { "X-Portal-Session": token }) },
    body: body && JSON.stringify(body),
  });
  const data = await r.json();
  if (r.status === 401 && token) { expired(); throw new Error(data.error); }
  if (!r.ok) throw new Error(data.error);
  return data;
}

function expired() {
  $("#modal").hidden = false;
  $("#modal").innerHTML = `<div class="box"><h4>Message from webpage</h4><div class="in"><b>SESSION EXPIRED</b>Your progress could not be saved.<br>Please start again from page 1.<br><button id="ok">OK</button></div></div>`;
  $("#ok").onclick = () => { $("#modal").hidden = true; token = ""; signIn(); };
}

function signIn(message = "") {
  clearTimeout(timer);
  main.innerHTML = `<h2>APPLICANT SIGN IN</h2><div class="body"><p class="warn">${esc(message)}</p>
  <table><tr><th><label for="licence">Licence number *</label></th><td><input type="text" id="licence"></td></tr>
  <tr><th><label for="password">Password *</label></th><td><input type="password" id="password"></td></tr></table>
  <p>Demo applicant: ANY-2017-004471, password queue-1234</p><button class="go" id="enter">ENTER PORTAL</button></div>`;
  $("#enter").onclick = async () => {
    try { token = (await api("/login", { licence_number: $("#licence").value, password: $("#password").value })).session_token; }
    catch (e) { return signIn(e.message); }
    const { data } = await api("/notices");
    $("#notices").innerHTML = data.map((n) => `<p><b>${esc(n.title)}</b><br>${esc(n.body)}</p>`).join("");
    if (limit) timer = setTimeout(expired, limit * 1000);
    step = 1; form = {}; show();
  };
}

const row = (k, v) => `<tr><th>${k}</th><td>${v}</td></tr>`;
const tick = (id, text) => `<p><label><input type="checkbox" id="${id}"> ${text}</label></p>`;
const pages = [
  ["READ INSTRUCTIONS", async () => `<p>Before you begin, please keep ready:</p><ol><li>Your licence</li><li>A photocopy of your licence</li><li>A photocopy of the photocopy</li><li>One (1) free afternoon</li></ol><p class="warn">Do not refresh this page. Do not leave this page. Do not look away from this page.</p>`],
  ["APPLICANT CATEGORY", async () => `<table>${row("Category *", `<select id="category"><option>General</option><option>General (Other)</option><option>Other (General)</option></select>`)}${row("Sub-category *", `<select><option>Not applicable</option></select>`)}${row("Reason for category *", `<input type="text" value="As above">`)}</table>`],
  ["SELECT LICENCE", async () => { const { data } = await api("/licences"); form.licence_id = data[0].id; return `<table class="grid"><tr><th></th><th>Number</th><th>Class</th><th>Expires</th></tr>${data.map((l) => `<tr><td><input type="radio" checked aria-label="${esc(l.number)}"></td><td>${esc(l.number)}</td><td>${esc(l.class)}</td><td class="warn">${esc(l.expires_on)}</td></tr>`).join("")}</table>`; }],
  ["CONFIRM DETAILS", async () => { const { data: l } = await api("/licences/" + form.licence_id); return `<table>${row("Holder", esc(l.holder))}${row("Licence number", esc(l.number))}${row("Address on file", esc(l.address))}${row("Has your name changed? *", "<select><option>No</option></select>")}${row("Are you sure? *", "<select><option>Yes</option></select>")}</table>`; }],
  ["UPLOAD NOTHING", async () => `<p>No documents are required for this service.</p><p>Please upload no documents (max 20 KB, .jpg only).</p><table>${row("Document 1 (not required) *", "<input type='text' value='None'>")}${row("Document 2 (not required) *", "<input type='text' value='None'>")}</table>`],
  ["DECLARATION", async () => `<p>I declare that the declarations declared above are declared by me.</p>${tick("declaration", "I accept the declaration *")}`],
  ["SELECT OFFICE", async () => { const { data } = await api("/offices"); return `<table>${row("Office *", `<select id="office">${data.map((o) => `<option value="${o.id}">${esc(o.name)}</option>`).join("")}</select>`)}</table><p>Offices are open Monday to Saturday, excluding most days.</p>`; }],
  ["SELECT SLOT", async () => { const { data } = await api("/slots?office_id=" + form.office_id + "&weekday="); return `<table class="grid"><tr><th></th><th>Date</th><th>Day</th><th>Time</th><th>Places</th></tr>${data.map((s) => `<tr class="${s.remaining ? "" : "full"}"><td><input type="radio" name="slot" value="${s.id}" aria-label="${s.weekday} ${s.date} ${s.time}" ${s.remaining ? "" : "disabled"}></td><td>${s.date}</td><td>${s.weekday}</td><td>${s.time}</td><td>${s.remaining || "FULL"}</td></tr>`).join("")}</table>`; }],
  ["SERVICE AND FEE", async () => { const { data } = await api("/services"); return `<table class="grid"><tr><th></th><th>Service</th><th>Fee at counter</th><th>Ready in</th></tr>${data.map((s) => `<tr><td><input type="radio" name="service" value="${s.code}" aria-label="${esc(s.name)}"></td><td>${esc(s.name)}</td><td>\u20b9${s.fee.toLocaleString("en-IN")}</td><td>${s.processing_days} days</td></tr>`).join("")}</table>`; }],
];

function keep() { // Returns a complaint if the page isn't complete.
  if (step === 6) { form.declaration = $("#declaration").checked; if (!form.declaration) return "You must accept the declaration."; }
  if (step === 7) form.office_id = $("#office").value;
  if (step === 8) { const s = $("[name=slot]:checked"); if (!s) return "Select a slot."; form.slot_id = Number(s.value); }
  if (step === 9) { const s = $("[name=service]:checked"); if (!s) return "Select a service."; form.service_code = s.value; }
}

async function show(message = "") {
  const [title, body] = pages[step - 1];
  const html = await body();
  main.innerHTML = `<h2>${title}<em>PAGE ${step} OF 9</em></h2><div class="steps">${pages.map((_, i) => `<span class="${i + 1 < step ? "done" : i + 1 === step ? "on" : ""}">${i + 1}</span>`).join("")}</div>
  <div class="body">${html}<p class="warn">${esc(message)}</p><button class="go" id="next">${step === 9 ? "SUBMIT APPLICATION" : "SAVE AND PROCEED"}</button><button type="button">RESET</button></div>`;
  $("#next").onclick = async () => {
    const complaint = keep();
    if (complaint) return show(complaint);
    if (step < 9) { step++; return show(); }
    try {
      const { data } = await api("/renewals", { licence_id: form.licence_id, slot_id: form.slot_id, service_code: form.service_code, declaration: true });
      clearTimeout(timer);
      await api("/renewals");
      main.innerHTML = `<h2>APPLICATION RECEIVED</h2><div class="body"><p>Your reference is <b>${esc(data.reference)}</b>.</p><p>Fee payable at counter: \u20b9${data.fee.toLocaleString("en-IN")}</p><p>Please print this page three times.</p></div>`;
    } catch (e) { if (token) show(e.message); }
  };
}
signIn();
