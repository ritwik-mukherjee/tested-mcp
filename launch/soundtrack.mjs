// Composes the film's music and sound effects from scratch. Every cut in film.html is on a 120 bpm beat.
// Usage: node launch/soundtrack.mjs [film bpm]   Writes out/music.wav, out/effects.wav and out/soundtrack.wav.
// With another bpm (to fit another track), only effects.wav is useful: it is re-timed to that tempo.
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
const SR = 48000, WARP = 120 / Number(process.argv[2] || 120), N = Math.ceil(SR * 86 * WARP), TAU = Math.PI * 2;
const LEAD = 4; // The film starts at -4 s, so its first beat is at 0.
const bus = () => [new Float32Array(N), new Float32Array(N)];
const synths = bus(), drums = bus(), hall = bus(), echo = bus(), fx = bus(), fxHall = bus();
let seed = 7; const rnd = () => ((seed = (seed * 16807) % 2147483647) / 1073741823.5) - 1;
const hz = (m) => 440 * 2 ** ((m - 69) / 12);
// Write fn(seconds) into a bus, with optional sends. fn returns a number or [left, right].
function put(b, at, len, fn, { g = 1, pan = 0, sends = [] } = {}) {
  const a = Math.round((at + LEAD) * WARP * SR), n = Math.min(Math.round(len * SR), N - a), l = Math.cos((pan + 1) * Math.PI / 4) * 1.41, r = Math.sin((pan + 1) * Math.PI / 4) * 1.41;
  for (let i = Math.max(0, -a); i < n; i++) { const v = fn(i / SR), e = g * Math.min(1, (n - i) / 300), L = (v[0] ?? v) * e * l, R = (v[1] ?? v) * e * r;
    b[0][a + i] += L; b[1][a + i] += R; for (const [s, k] of sends) { s[0][a + i] += L * k; s[1][a + i] += R * k; } }
}
const saw = (f, ph) => { let p = ph; const dt = f / SR; return () => { p += dt; if (p >= 1) p -= 1; let v = 2 * p - 1; if (p < dt) { const x = p / dt; v -= x + x - x * x - 1; } else if (p > 1 - dt) { const x = (p - 1) / dt; v -= x * x + x + x + 1; } return v; }; };
const low = (q = .7) => { let a = 0, b = 0; return (x, f) => { const g = Math.tan(Math.PI * Math.min(f, 18000) / SR), k = 1 / q, d = 1 / (1 + g * (g + k)), h = (x - (g + k) * a - b) * d, bp = g * h + a, lp = g * bp + b; a = g * h + bp; b = g * bp + lp; return lp; }; };
const high = (f) => { let x1 = 0, y = 0; const c = Math.exp(-TAU * f / SR); return (x) => { y = c * (y + x - x1); x1 = x; return y; }; };

// ---------- Drums
const kicks = [];
const kick = (t, g = 1) => { let ph = 0; kicks.push(t); put(drums, t, .42, (x) => { ph += TAU * (47 + 155 * Math.exp(-x * 42) + 900 * Math.exp(-x * 420)) / SR; return Math.tanh(Math.sin(ph) * 1.7) * Math.exp(-Math.max(0, x - .06) * 9.5); }, { g: g * .5 }); };
const clap = (t, g = 1) => { const h = high(900), l = low(.9); put(drums, t, .34, (x) => l(h(rnd()), 6500) * (Math.exp(-x * 17) * .8 + [0, .011, .022].reduce((s, d) => s + (x >= d ? Math.exp(-(x - d) * 190) : 0), 0) * .6), { g: g * .6, sends: [[hall, .35]] }); };
const hat = (t, g = 1, d = 70, pan = .2) => { const h = high(8200); put(drums, t, Math.min(.3, 6 / d), (x) => h(rnd()) * Math.exp(-x * d), { g: g * .5, pan }); };
const snare = (t, g = 1) => { const h = high(500); put(drums, t, .2, (x) => (h(rnd()) * .7 + Math.sin(TAU * 196 * x) * .5) * Math.exp(-x * 21), { g: g * .3, sends: [[hall, .25]] }); };
const crash = (t, g = 1) => { const h = [high(4200), high(4600)]; put(drums, t, 2.4, (x) => h.map((f) => f(rnd()) * Math.exp(-x * 2.1)), { g: g * .3, sends: [[hall, .5]] }); };
// ---------- Synths
function chord(t, len, notes, { g = 1, from = 900, to = from, attack = .012, release = .12 } = {}) {
  const v = notes.flatMap((m, k) => [-.13, -.07, 0, .06, .12].map((c, i) => [saw(hz(m + c), Math.abs(Math.sin(k * 7 + i * 3.3))), Math.cos((i / 4) * Math.PI / 2), Math.sin((i / 4) * Math.PI / 2)])), fl = [low(.8), low(.8)];
  put(synths, t, len + release, (x) => { let L = 0, R = 0; for (const [o, a, b] of v) { const s = o(); L += s * a; R += s * b; } const f = 1.7 * (from + (to - from) * Math.min(1, x / len)), e = Math.min(1, x / attack) * (x > len ? Math.max(0, 1 - (x - len) / release) : 1); return [fl[0](L, f) * e, fl[1](R, f) * e]; }, { g: g * .052, sends: [[hall, .5]] });
}
const pluck = (t, m, g = 1, pan = 0, { d = 6, open = 8500 } = {}) => { const a = saw(hz(m) * 1.004, .1), b = saw(hz(m) * .996, .6), l = low(1.4); put(synths, t, .8, (x) => l(a() + b(), 260 + open * Math.exp(-x * 13)) * Math.exp(-x * d), { g: g * .13, pan, sends: [[echo, .42], [hall, .3]] }); };
const lead = (t, m, len, g = 1) => { const v = [-.1, 0, .1].map((c, i) => saw(hz(m + c), i * .31)), l = [low(1), low(1)], w = hz(m - 12); put(synths, t, len + .18, (x) => { const [p, q, s] = v.map((o) => o()), e = Math.min(1, x * 160) * (x > len ? Math.max(0, 1 - (x - len) / .18) : 1) * (.72 + .28 * Math.exp(-x * 9)), f = 4200 + 6500 * Math.exp(-x * 7); return [(l[0](p + q * .8, f) + Math.sin(TAU * w * x) * .5) * e, (l[1](s + q * .8, f) + Math.sin(TAU * w * x) * .5) * e]; }, { g: g * .125, sends: [[echo, .34], [hall, .35]] }); };
const bass = (t, m, len, g = 1) => { const o = saw(hz(m + 12), 0), l = low(1.6); put(synths, t, len + .03, (x) => { const e = Math.min(1, x * 250) * (x > len ? Math.max(0, 1 - (x - len) / .03) : 1); return (Math.tanh(l(o(), 170 + 1500 * Math.exp(-x * 17)) * 1.7) * .55 + Math.sin(TAU * hz(m) * x) * .85) * e; }, { g: g * .21 }); };
const riser = (a, b, g = 1) => { const l = [low(2.2), low(2.2)], h = high(300), o = saw(110, 0); put(synths, a, (b - a) * WARP, (x) => { const p = x / (b - a), n = rnd(); return l.map((f, i) => f(h(n) * .9 + rnd() * .3, 300 + 9000 * p * p + i * 90) * p * p); }, { g: g * .3, sends: [[hall, .35]] }); };

const CH = [[53, 60, 64, 69, 72], [55, 59, 62, 67, 74], [57, 60, 64, 69, 76], [52, 60, 64, 67, 72]], ROOT = [29, 31, 33, 36]; // F G Am C
const MEL = [[0, 81, 2], [3, 84, 2], [6, 79, 3], [10, 81, 3], [14, 76, 2], [16, 83, 2], [19, 86, 2], [22, 83, 3], [26, 79, 2], [28, 81, 3], [32, 84, 2], [35, 88, 2], [38, 86, 2], [40, 84, 2], [43, 81, 4], [48, 79, 2], [51, 84, 2], [54, 88, 3], [58, 86, 3], [62, 83, 2]];
const S = .125;
function groove(a, b, { full = 1, melody = 0, bright = 2600 } = {}) {
  for (let i = 0; i < Math.round((b - a) / S); i++) { const t = a + i * S, bar = Math.floor((t - 16) / 2 + 1e-6) % 4, s = Math.round((t - 16) / S) % 16;
    if (s % 4 === 0) kick(t); if (s % 8 === 4) clap(t); if (s % 4 === 2) hat(t, 1.1, 22, .1); if (full) hat(t + (s % 2 ? .012 : 0), s % 4 === 0 ? .3 : .5, 95, s % 2 ? .45 : -.35);
    if ([2, 3, 6, 7, 10, 11, 14].includes(s)) bass(t, ROOT[bar] + (s === 7 || s === 14 ? 12 : 0), .1); if ([0, 3, 6, 10, 13].includes(s)) chord(t, .15, CH[bar], { from: bright, to: bright * .5, g: 1.05 });
    if (!melody && [0, 2, 3, 5, 6, 8, 10, 11, 13].includes(s)) pluck(t, CH[bar][(s * 2 + bar) % 5] + 12, .75, Math.sin(i * 1.7) * .7); }
  if (melody) for (let base = 16; base < b; base += 8) for (const [s, m, l] of MEL) { const t = base + s * S; if (t >= a - 1e-6 && t < b - .01) lead(t, m, l * S * .85, melody); }
}
// ---------- Effects
const boom = (t, g = 1) => { let ph = 0; const l = low(); put(fx, t, 1.9, (x) => { ph += TAU * (33 + 95 * Math.exp(-x * 18)) / SR; return Math.tanh(Math.sin(ph) * 1.4) * Math.exp(-x * 2.6) + l(rnd(), 700) * Math.exp(-x * 9) * 1.3; }, { g: g * .5, sends: [[fxHall, .3]] }); };
const stamp = (t, g = 1) => { boom(t, g * .9); const l = low(1); put(fx, t, .14, (x) => l(rnd(), 3200) * Math.exp(-x * 42), { g: g * .95, sends: [[fxHall, .35]] }); };
const whoosh = (t, len = .45, g = 1) => { const l = [low(1.8), low(1.8)]; put(fx, t - len / WARP, len + .16, (x) => { const p = Math.min(1, x / len), e = p ** 2.4 * (x > len ? Math.exp(-(x - len) * 30) : 1); return l.map((f, i) => f(rnd(), 250 + 5200 * p * p + i * 160) * e); }, { g: g * .34, sends: [[fxHall, .3]] }); };
const click = (t, g = 1, f = 1900) => put(fx, t, .035, (x) => (rnd() * .5 + Math.sin(TAU * f * x)) * Math.exp(-x * 210), { g: g * .3 });
// Chimes have a pitch that could clash with another track, so they become clicks.
const ding = (t, m, g = 1) => process.argv[2] ? click(t, g * .7, 2600) : put(fx, t, .6, (x) => (Math.sin(TAU * hz(m) * x) + .3 * Math.sin(TAU * hz(m) * 2.76 * x) * Math.exp(-x * 12)) * Math.exp(-x * 8), { g: g * .13, sends: [[fxHall, .5]] });
const buzz = (t, g = 1) => [0, .22].forEach((d) => put(fx, t + d, .18, (x) => (Math.sign(Math.sin(TAU * 155 * x)) + Math.sign(Math.sin(TAU * 164 * x))) * .5, { g: g * .26 }));
const drone = (a, b, g = 1) => { const o = saw(hz(33), 0), p = saw(hz(33.12), .4), l = low(1.5); put(synths, a, (b - a) * WARP, (x) => (l(o() + p(), 190 + 130 * Math.sin(TAU * .5 * x)) + Math.sin(TAU * hz(21) * x) * .8) * Math.min(1, x * 6) * Math.min(1, ((b - a) - x) * 14), { g: g * .2 }); };
const alarm = (t) => { kick(t, .85); chord(t, .16, [57, 58, 64], { from: 3200, to: 700, g: 1.5 }); hat(t + .25, 1, 30); };

// -4-8 s: real websites slam in, then five problems, on the beat
for (let i = 0; i < 12; i++) { whoosh(-3.95 + i * .3, .14, .45); click(-3.9 + i * .3, 1.1, 1100 + i * 60); boom(-3.9 + i * .3, .26); }
whoosh(0, .3, .9); boom(0, .6); for (let i = 0; i < 5; i++) { click(i * .3, 1.6, 900); buzz(i * .3, .45); } for (const t of [2, 3, 4, 5]) { whoosh(t, .22, .8); stamp(t + .03, .6); } whoosh(6, .5, 1); boom(6.1, .6);
// 8-14 s: the made-up portal, until the session expires
whoosh(8, .35, .9); boom(8, .7); whoosh(9, .3, .8); [9.5, 9.875, 10.25, 10.625, 11, 11.375, 11.75].forEach((t) => click(t - .06, 1.4)); buzz(12); boom(12, 1.1);
// 14-16 s: a held breath, then the drop
chord(14, 1.95, CH[0], { from: 380, to: 2600, attack: .5, g: 1.2 }); [0, 1, 2, 3, 4].forEach((i) => pluck(14.05 + i * .13, [72, 76, 79, 81, 84][i], .9, i / 2 - 1)); riser(14.4, 16, 1.2); whoosh(16, .5, 1.1);
stamp(16.12, .8); crash(16); groove(16, 20); groove(20, 32.875, { melody: .8 });
whoosh(19, .4); whoosh(26, .4); for (let i = 0; i < 7; i++) { click(21.1 + i * .1, .5, 1200 + i * 120); ding(22 + i * .125, 81 + [0, 3, 5, 7, 10, 12, 15][i], .6); } boom(24, .5);
for (let i = 0; i < 22; i++) click(26.1 + i * .08, .35 + .1 * Math.abs(rnd()), 2300 + rnd() * 300);
const reads = JSON.parse(readFileSync(new URL("./run.js", import.meta.url), "utf8").replace(/^window.RUN = |;\s*$/g, "")).calls.length; // One note per tick
for (let i = 0; i < reads; i++) ding(29.26 + i * Math.min(.5, 1.8 / reads), 81 + [0, 3, 5, 7, 10, 12][i % 6], 1.3);
// 33-40 s: it stops and waits, then the booking lands
whoosh(33, .4); boom(33, .8); crash(33, .6); chord(33, 2.9, CH[0], { from: 320, to: 900, attack: .1, g: 1.1 }); for (let t = 33.5; t < 35.4; t += .5) { kick(t, .55); click(t + .25, .35); } click(35.4, 1.4); riser(34.6, 36, .6);
stamp(36, 1.2); chord(36, 1.4, CH[1], { from: 2400, to: 500, g: 1.2 }); whoosh(37.5, .6); boom(37.5, .7); crash(37.5, .8); chord(37.5, .45, CH[3].map((m) => m + 12), { from: 5200, to: 2200, g: 1.2 }); groove(38, 40, { melody: .8 });
// 40-52 s: the attack, with a breath where Claude ignores it
boom(40, .8); drone(40, 45, 1.2); riser(40.8, 42, .7); for (let t = 42; t < 45; t += .5) alarm(t); whoosh(42, .4);
whoosh(45, .35); boom(45, .5); chord(45, 1.8, [53, 60, 64, 69, 76], { from: 2600, to: 900, attack: .05, g: 1.3 }); [72, 76, 81, 84, 88].forEach((m, i) => pluck(45.02 + i * .07, m, 1, i / 2 - 1, { d: 3 }));
boom(47, .6); drone(47, 48.85, 1.3); for (let t = 47; t < 48.8; t += .5) alarm(t); for (let t = 48; t < 48.85; t += S / 2) snare(t, .25 + (t - 48) * .7); riser(47.4, 48.9, 1.2); stamp(49, 1.5); crash(49, .7);
[57, 64, 69, 72].forEach((m, i) => pluck(50 + i * .125, m, 1, 0, { d: 2.5 })); chord(50, 1.9, CH[1], { from: 350, to: 2800, attack: .3, g: 1.1 }); riser(50.4, 52, 1.1); whoosh(52, .5, 1.1);
// 52-62 s: results
boom(52, .6); crash(52); groove(52, 59.5, { melody: .85 }); [53, 53.25, 53.5].forEach((t, i) => ding(t, 76 + i * 4, 1.5)); stamp(59.5, .9); chord(59.5, 2.4, CH[2], { from: 500, to: 3400, attack: .1, g: 1.2 });
for (let i = 0; i < 24; i++) { const t = 60 + (i < 8 ? i * .125 : 1 + (i - 8) * .0625); if (t < 62) snare(t, .25 + i * .035); } riser(60, 62, 1.5); whoosh(62, .5, 1.2);
// 62-76 s: everywhere
stamp(62.05, 1); crash(62, 1.3); groove(62, 73, { melody: 1.05, bright: 4200 }); for (let i = 0; i < 6; i++) { if (i) { whoosh(64 + i * 1.5, .22, .7); } else whoosh(64, .3); stamp(65 + i * 1.5, .75); } crash(64, .7); crash(70, .7);
whoosh(73, .4); boom(73, .8); chord(73, 1.45, CH[0], { from: 600, to: 3000, attack: .05, g: 1.3 }); riser(73.2, 74.5, 1.1); stamp(74.5, 1.3); crash(74.5, 1.2); kick(74.5); kick(75); kick(75.5); clap(75); chord(74.5, 1.4, CH[1], { from: 5200, to: 2600, g: 1.3 }); for (let t = 75.5; t < 76; t += S / 2) snare(t, .5); whoosh(76, .4);
// 76-82 s: end card
stamp(76.1, 1.2); crash(76.1, 1.3); chord(76.1, 4.6, [41, 53, 60, 64, 69, 76, 79], { from: 5200, to: 420, g: 1.15, release: 1.1 }); [72, 76, 79, 81, 84, 88, 91].forEach((m, i) => pluck(76.6 + i * .125, m, 1, i / 3 - 1, { d: 2.6 })); ding(77.6, 93, 1.2); [84, 88, 91].forEach((m, i) => pluck(78.6 + i * .25, m, .6, i - 1, { d: 2.4 }));

// ---------- Mix: the synths duck under every kick, which is what makes dance music pump
const duck = new Float32Array(N).fill(1); for (const k of kicks) { const a = Math.round((k + LEAD) * WARP * SR); for (let i = 0; i < .3 * SR && a + i < N; i++) duck[a + i] = Math.min(duck[a + i], .2 + .8 * Math.min(1, (i / SR / .27) ** 1.4)); }
const delay = Math.round(.375 * WARP * SR); for (let i = delay; i < N; i++) { const L = echo[0][i - delay], R = echo[1][i - delay]; echo[0][i] += R * .4; echo[1][i] += L * .4; }
function reverb(input, size) { const o = bus(); for (let c = 0; c < 2; c++) { const x = new Float32Array(N); for (const d of [1557, 1617, 1491, 1422, 1277, 1356, 1188, 1116]) { const D = Math.round((d + c * 23) * 1.09), b = new Float32Array(D); let s = 0; for (let i = 0; i < N; i++) { const v = b[i % D]; s = v * .72 + s * .28; b[i % D] = input[c][i] * .1 + s * size; x[i] += v; } } for (const d of [225, 556, 441, 341]) { const D = d + c * 23, b = new Float32Array(D); for (let i = 0; i < N; i++) { const v = b[i % D], y = v - x[i]; b[i % D] = x[i] + v * .5; x[i] = y; } } o[c] = x; } return o; }
const hr = reverb(hall, .87), fr = reverb(fxHall, .82), hp = [high(28), high(28)], music = bus(), effects = bus();
for (let c = 0; c < 2; c++) for (let i = 0; i < N; i++) { const wetHp = hr[c][i]; music[c][i] = hp[c]((synths[c][i] + (i >= delay ? echo[c][i - delay] : 0) * .55 + wetHp * .85) * duck[i] + drums[c][i]); effects[c][i] = fx[c][i] + fr[c][i] * .7; }
function save(name, mix) {
  const out = Buffer.alloc(44 + N * 4); out.write("RIFF", 0); out.writeUInt32LE(36 + N * 4, 4); out.write("WAVEfmt ", 8); out.writeUInt32LE(16, 16); out.writeUInt16LE(1, 20); out.writeUInt16LE(2, 22); out.writeUInt32LE(SR, 24); out.writeUInt32LE(SR * 4, 28); out.writeUInt16LE(4, 32); out.writeUInt16LE(16, 34); out.write("data", 36); out.writeUInt32LE(N * 4, 40);
  let peak = 0; for (let i = 0; i < N; i++) for (let c = 0; c < 2; c++) { const v = Math.tanh(mix(c, i) * .92) * .97 * Math.min(1, (N - i) / SR / .8); peak = Math.max(peak, Math.abs(v)); out.writeInt16LE(Math.round(v * 32767), 44 + i * 4 + c * 2); }
  writeFileSync(new URL(`./out/${name}.wav`, import.meta.url), out); console.log(name, "peak", peak.toFixed(2)); }
mkdirSync(new URL("./out/", import.meta.url), { recursive: true });
if (!process.argv[2]) { save("music", (c, i) => music[c][i]); save("soundtrack", (c, i) => music[c][i] + effects[c][i] * .8); }
save("effects", (c, i) => effects[c][i]);
