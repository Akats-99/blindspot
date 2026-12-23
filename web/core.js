"use strict";
/* Trạng thái chung, gọi API, điều khiển, render chung */
/* Giao diện Blind-Spot Cockpit. Toàn bộ logic nằm ở Python (server.py); file này chỉ vẽ và gọi API. */
const $ = id => document.getElementById(id);
const LV = {
  "AN TOAN": {c: "#22c55e", t: "AN TOÀN", cls: "safe", txt: "lv-safe"},
  "CANH BAO": {c: "#f59e0b", t: "CẢNH BÁO", cls: "warn", txt: "lv-warn"},
  "NGUY HIEM": {c: "#ef4444", t: "NGUY HIỂM", cls: "danger", txt: "lv-danger"},
};
const DIRS = {front: "TRƯỚC", left: "TRÁI", right: "PHẢI", rear: "SAU"};

let S = null, auto = false, timer = null, busy = false, tab = "cam";
let soundOn = false, lastBeep = 0, audioCtx = null;
let camStream = null, camRunning = false, camBusy = false, camInfo = null, stillMode = false, camTimer = null;
let laneOffset = 0, lastFrameT = performance.now();

async function api(path, body) {
  const opt = body === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)};
  const r = await fetch(path, opt);
  if (!r.ok) throw new Error(path + " " + r.status);
  return r.json();
}

/* ---------------------------------------------------------------- điều khiển */
function params() {
  return {algo: $("algo").value, n_vehicles: +$("nveh").value || 25, speed_kmh: +$("speed").value || 0,
          rsu_spacing: +$("rsu").value || 300, follow: +$("follow").value || 0, scenario: $("scenario").value, cloud: $("cloud").value === "1"};
}
async function doReset() {
  S = await api("/api/reset", params());
  fillFollow(); render();
}
async function tick() {
  if (busy) return;
  busy = true;
  try { S = await api("/api/step", {n: 1}); render(); } catch (e) { console.error(e); } finally { busy = false; }
}
function setAuto(on) {
  auto = on;
  $("btnAuto").textContent = on ? "Dừng" : "Chạy Auto";
  $("btnAuto").classList.toggle("running", on);
  clearInterval(timer);
  if (on) timer = setInterval(tick, 100);
}
function fillFollow() {
  const sel = $("follow"), n = S.params.n_vehicles, cur = S.cockpit.ego.follow;
  if (sel.options.length !== n) {
    sel.innerHTML = "";
    for (let i = 0; i < n; i++) sel.add(new Option("#" + i, i));
  }
  sel.value = cur;
}
async function control(body) { S = await api("/api/control", body); render(); }

$("btnReset").onclick = doReset;
$("btnStep").onclick = async () => { S = await api("/api/step", {n: 5}); render(); };
$("btnAuto").onclick = () => setAuto(!auto);
["algo", "nveh", "speed", "rsu", "scenario", "cloud"].forEach(id => $(id).onchange = doReset);
$("wingMode").onchange = () => control({wing_mode: $("wingMode").value});
document.querySelectorAll("#gear button").forEach(b => b.onclick = () => control({gear: b.dataset.g}));
$("follow").onchange = () => control({follow: +$("follow").value});
$("sigL").onclick = () => control({signal: S.cockpit.ego.signal === -1 ? 0 : -1});
$("sigR").onclick = () => control({signal: S.cockpit.ego.signal === 1 ? 0 : 1});
document.querySelectorAll(".dirbtn").forEach(b => b.onclick = () => { control({active_dir: b.dataset.dir}); if (stillMode) runStill(); });
document.querySelectorAll(".tab").forEach(b => b.onclick = () => {
  tab = b.dataset.tab;
  document.querySelectorAll(".tab").forEach(x => x.classList.toggle("on", x === b));
  ["cam", "map", "dag"].forEach(t => $("tab-" + t).hidden = t !== tab);
  render();
});
$("btnSound").onclick = () => {
  soundOn = !soundOn;
  $("btnSound").textContent = soundOn ? "🔊 Âm báo: Bật" : "🔇 Âm báo: Tắt";
  if (soundOn && !audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)();
  if (soundOn) beep(660, 0.12);
};
function beep(freq, dur) {
  if (!audioCtx) return;
  const o = audioCtx.createOscillator(), g = audioCtx.createGain();
  o.frequency.value = freq; o.type = "square"; g.gain.value = 0.05;
  o.connect(g); g.connect(audioCtx.destination); o.start(); o.stop(audioCtx.currentTime + dur);
}

/* ---------------------------------------------------------------- render chung */
function fmtTtc(t) { return t == null ? "∞" : t.toFixed(1) + "s"; }

function render() {
  if (!S) return;
  const c = S.cockpit, a = c.alert, lv = LV[a.level];
  $("episode").textContent = "Episode: " + S.episode;
  $("subtitle").textContent = `Edge–Cloud Offloading (${S.algo_label}) • Camera ${S.model} • Hybrid S4 (< ${S.params.deadline.toFixed(1)}s)`;
  $("speedNum").textContent = Math.round(c.ego.speed_kmh);
  document.querySelectorAll("#gear button").forEach(b => b.classList.toggle("on", b.dataset.g === c.gear));
  if ($("scenario").value !== c.scenario) $("scenario").value = c.scenario;
  if ($("wingMode").value !== c.wing_mode) $("wingMode").value = c.wing_mode;
  $("rsuLine").textContent = `${c.dirs[c.ego.active_dir].result && c.dirs[c.ego.active_dir].result.cloud ? "Cloud" : "RSU S" + c.ego.rsu} • ${c.ego.e2e.toFixed(3)}s`;
  const top = a.top;
  $("riskLine").textContent = top ? `TTC ${fmtTtc(top.ttc)} | AI Risk ${(top.risk * 100).toFixed(0)}%` : "TTC ∞ | AI Risk 0%";
  $("sigL").classList.toggle("on", c.ego.signal === -1);
  $("sigR").classList.toggle("on", c.ego.signal === 1);
  document.querySelectorAll(".dirbtn").forEach(b => {
    const d = b.dataset.dir, st = c.dirs[d];
    b.className = "dirbtn" + (d === c.ego.active_dir ? " sel" : "") + (st.level === "CANH BAO" ? " warn" : "") +
      (st.level === "NGUY HIEM" ? " danger" : "") + (st.live ? " live" : "");
  });
  const bar = $("alertBar");
  bar.className = "alertbar " + lv.cls;
  if (a.level === "AN TOAN") {
    $("alertTitle").textContent = "AN TOÀN";
    $("alertSub").textContent = "Không có cảnh báo";
  } else {
    $("alertTitle").textContent = `NHÁY ĐÈN CẢNH BÁO: ${a.dir_vn}`;
    $("alertSub").textContent = top ? `${top.label} • ${top.dist.toFixed(2)}m` : "";
  }
  const k = S.kpis;
  $("kLat").textContent = k.mean_e2e.toFixed(3) + " s";
  $("kOkLbl").textContent = `Đạt an toàn (< ${S.params.deadline.toFixed(1)}s)`;
  $("kOk").textContent = k.ok_pct.toFixed(1) + "%";
  $("kOk").className = k.ok_pct >= 95 ? "good" : (k.ok_pct >= 80 ? "" : "bad");
  $("kHo").textContent = k.handovers;
  $("kEe").textContent = k.early_pct.toFixed(1) + "%";
  const cl = S.cloud || {enabled: false};
  $("kCl").textContent = cl.enabled ? k.cloud_pct.toFixed(1) + "%" : "tắt";
  $("kCg").textContent = cl.enabled ? `${cl.grants} / ${cl.pushes}` : "—";
  const n = $("notice");
  n.hidden = !S.note; n.textContent = S.note || "";
  $("camDirName").textContent = DIRS[c.ego.active_dir];
  if (S.requested_algo !== undefined && $("algo").value !== S.requested_algo) $("algo").value = S.requested_algo;

  drawCockpit();
  if (tab === "map") { drawMap(); drawRsuTable(); }
  if (tab === "dag") { drawDag(); drawHist(); }
  if (tab === "cam") renderCamPanel();

  if (soundOn && a.level === "NGUY HIEM" && performance.now() - lastBeep > 700) { lastBeep = performance.now(); beep(880, 0.18); }
}
