"use strict";
// Bench page for assembling a unit. Talks to /api/factory (see src/rackhud/factory.py).
const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...kids) => {
  const n = Object.assign(document.createElement(tag), props);
  n.append(...kids);
  return n;
};
const TAG = { ok: "PASS", bad: "FAIL", warn: "CHECK", todo: "TO DO", busy: "BUSY" };
const BUTTON = { eeprom: "Set", flash: "Install", reboot: "Restart" }; // anything else is a manual "Test"
let soaking = false;

async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-RackHUD": "1" },
    body: JSON.stringify(body),
  });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || `Error ${r.status}`);
  return j;
}

let msgTimer;
function say(text) {
  $("msg").textContent = text;
  clearTimeout(msgTimer);
  msgTimer = setTimeout(() => { $("msg").textContent = ""; }, 6000);
}

async function act(body, done) {
  try {
    await api("/api/factory", body);
    if (done) say(done);
    await refresh();
  } catch (e) { say(e.message); }
}

let last = "";
async function refresh() {
  let s;
  try { s = await api("/api/factory"); } catch (e) { say(e.message); return; }
  $("serial").textContent = s.serial;
  for (const b of document.querySelectorAll("[data-power]")) b.setAttribute("aria-pressed", b.dataset.power === s.power);

  const key = JSON.stringify(s.checks);
  if (key !== last) { // redraw only on change, so a tap never lands on a button being replaced
    last = key;
    $("checks").replaceChildren(...s.checks.map((c) => {
      const li = el("li", { className: c.state },
        el("span", { className: "tag", textContent: TAG[c.state] }),
        el("strong", { textContent: c.title }),
        el("span", {}, c.value, ...(c.help ? [el("small", { textContent: c.help })] : [])));
      if (c.action) li.append(el("button", { textContent: BUTTON[c.action] || "Test", onclick: () => run(c.action) }));
      return li;
    }));
  }

  const k = s.soak, on = k.state === "running";
  const mins = (x) => `${Math.floor(x / 60)} min`;
  $("soak-state").className = k.state;
  $("soak-state").textContent = {
    running: `Running, ${mins(k.elapsed || 0)} of ${mins(k.seconds || 3600)}`,
    passed: "Passed",
    failed: `Failed: ${k.reason}`,
    stopped: "Stopped by hand",
  }[k.state] || "Not started";
  $("soak-bar").value = on ? 100 * k.elapsed / k.seconds : k.state === "passed" ? 100 : 0;
  $("soak-now").textContent = (on && [k.temp && `${k.temp} °C`, k.volts && `${k.volts.toFixed(2)} V`].filter(Boolean).join("  ")) || "-";
  $("soak-temp").textContent = k.max_temp ? `${k.max_temp} °C` : "-";
  $("soak-volts").textContent = k.min_volts ? `${k.min_volts.toFixed(2)} V` : "-";
  $("soak-go").textContent = on ? "Stop the soak" : "Start the soak";
  if (soaking && !on) closeTest();
  soaking = on;
}

// --- hands-on tests, full screen -------------------------------------------------------
function closeTest() {
  const t = $("test");
  t.hidden = true;
  t.className = "";
  t.removeAttribute("style");
  t.replaceChildren();
  t.onpointerdown = null;
  document.onkeydown = document.onpointermove = null;
}
function openTest(...kids) {
  closeTest();
  $("test").replaceChildren(...kids);
  $("test").hidden = false;
}
const answer = (id, ok, text, className = "") =>
  el("button", { textContent: text, className, onclick: () => { closeTest(); act({ action: "mark", id, ok }); } });
const verdict = (id, good = "Works", bad = "Faulty") => el("div", { className: "row" },
  answer(id, true, good, "primary"), answer(id, false, bad), el("button", { textContent: "Cancel", onclick: closeTest }));

const TESTS = {
  screen() {
    const colors = ["#f00", "#0f0", "#00f", "#fff", "#000"];
    let i = 0;
    openTest();
    const t = $("test");
    t.className = "fill";
    t.style.background = colors[0];
    t.onpointerdown = () => {
      i += 1;
      if (i < colors.length) { t.style.background = colors[i]; return; }
      openTest(el("p", { textContent: "Were all five colors even, with no stuck or dead pixels?" }), verdict("screen", "Clean", "Not clean"));
    };
  },
  touch() {
    const spots = [["0", "0", "", ""], ["0", "", "0", ""], ["", "0", "", "0"], ["", "", "0", "0"], ["calc(50% - 42px)", "calc(50% - 260px)", "", ""]];
    openTest(el("p", { textContent: "Tap all five dots with a finger" }), el("button", { textContent: "Cancel", onclick: closeTest }),
      ...spots.map(([top, left, right, bottom]) => {
        const d = el("button", { className: "dot", ariaLabel: "Target" });
        Object.assign(d.style, { top, left, right, bottom });
        d.onpointerdown = (e) => {
          if (e.pointerType !== "touch") { say("That arrived as a mouse click. If you used a finger, touch is not set up right."); return; }
          d.classList.add("hit");
          if (document.querySelectorAll(".dot.hit").length < spots.length) return;
          closeTest();
          act({ action: "mark", id: "touch", ok: true }, "Touch works");
        };
        return d;
      }));
  },
  sound() {
    const play = () => {
      const ac = new AudioContext(), t = ac.currentTime;
      [[-1, 440, 0], [1, 660, 0.9]].forEach(([pan, hz, at]) => {
        const o = ac.createOscillator(), g = ac.createGain(), p = ac.createStereoPanner();
        o.frequency.value = hz;
        p.pan.value = pan;
        g.gain.value = 0.25;
        o.connect(g).connect(p).connect(ac.destination);
        o.start(t + at);
        o.stop(t + at + 0.7);
      });
      setTimeout(() => ac.close(), 2500);
    };
    openTest(el("p", { textContent: "A low tone on the left, then a higher one on the right" }),
      el("button", { textContent: "Play again", onclick: play }), verdict("sound", "Heard both", "Not right"));
    play();
  },
  keyboard() {
    const seen = new Set();
    let moved = false;
    const shown = el("kbd");
    const state = el("p", { textContent: "Press at least 8 different keys, then move the pointer" });
    const update = () => {
      if (seen.size >= 8) state.textContent = moved ? "Keys and pointer both work" : "Keys work. Now move the pointer";
    };
    openTest(state, shown, verdict("keyboard"));
    document.onkeydown = (e) => {
      if (e.key !== "Tab" && e.key !== "Enter") e.preventDefault();
      seen.add(e.code);
      shown.textContent = [...seen].slice(-6).map((c) => c.replace(/^(Key|Digit)/, "")).join(" ");
      update();
    };
    document.onpointermove = (e) => { if (e.pointerType === "mouse") { moved = true; update(); } };
  },
  knob() {
    const names = { right: "Turn right", left: "Turn left", push: "Press the knob", k0: "Press K0" };
    const rows = Object.fromEntries(Object.entries(names).map(([id, text]) => [id, el("li", { textContent: text })]));
    const total = el("p", { textContent: "0 clicks" });
    let start;
    openTest(el("p", { textContent: "Do each of these. Every click of the knob must count exactly once." }),
      el("ul", { className: "inputs" }, ...Object.values(rows)), total,
      el("p", { className: "small", textContent: "Small screen upside down? Choose the other side." }),
      el("div", { className: "row" }, ...["left", "right"].map((side) => el("button", { textContent: `Pi on the ${side}`,
        onclick: () => api("/api/panel/side", { side }).catch((e) => say(e.message)) }))),
      verdict("knob"));
    const poll = async () => {
      if (!total.isConnected) return;
      try {
        const { inputs } = await api("/api/factory");
        start ||= inputs;
        for (const id in rows) rows[id].className = inputs[id] > start[id] ? "hit" : "";
        const right = inputs.right - start.right, left = inputs.left - start.left;
        total.textContent = `${right} clicks right, ${left} left`;
      } catch (e) { say(e.message); }
      setTimeout(poll, 250);
    };
    poll();
  },
};

function run(action) {
  if (action === "eeprom") return act({ action: "eeprom" }, "Saved. Restart to use the new settings.");
  if (action === "reboot") return restartPi();
  if (action === "flash") return api("/api/panel/flash", { firmware: "status" }).then(refresh, (e) => say(e.message));
  return TESTS[action]?.();
}
function restartPi() {
  return api("/api/power", { action: "reboot" }).then(() => say("Restarting"), (e) => say(e.message));
}

// Bright moving picture during the soak, so the GPU and backlight are loaded too. Tap to see the numbers.
function burnScreen() {
  const c = el("canvas", { id: "burn", width: 1024, height: 600 }), g = c.getContext("2d");
  openTest(c);
  $("test").className = "fill";
  $("test").onpointerdown = closeTest;
  const frame = (t) => {
    if (!c.isConnected) return;
    g.fillStyle = "#fff";
    g.fillRect(0, 0, 1024, 600);
    for (let i = 0; i < 400; i++) {
      g.fillStyle = `hsl(${(i * 7 + t / 20) % 360} 90% 60%)`;
      g.fillRect((i * 97 + t / 6) % 1024, (i * 61 + t / 9) % 600, 60, 60);
    }
    requestAnimationFrame(frame);
  };
  requestAnimationFrame(frame);
}

for (const b of document.querySelectorAll("[data-power]")) b.onclick = () => act({ action: "power", power: b.dataset.power });
$("soak-go").onclick = async () => {
  if (soaking) { act({ action: "soak_stop" }); return; }
  await act({ action: "soak_start" });
  if (soaking) burnScreen();
};
$("report").onclick = () => act({ action: "report" }, "Report saved on the card");
$("restart").onclick = restartPi;
$("customer").onclick = () => { location.href = "/"; };
refresh();
setInterval(refresh, 2000);
