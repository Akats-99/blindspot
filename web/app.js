"use strict";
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
          rsu_spacing: +$("rsu").value || 300, follow: +$("follow").value || 0};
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
["algo", "nveh", "speed", "rsu"].forEach(id => $(id).onchange = doReset);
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
  $("rsuLine").textContent = `RSU S${c.ego.rsu} • ${c.ego.e2e.toFixed(3)}s`;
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

/* ---------------------------------------------------------------- buồng lái */
const cv = $("cockpit"), cx = cv.getContext("2d");
const CW = cv.width, CH = cv.height, PX = 9, CY = CH * 0.56;
const P = (x, y) => [CW / 2 + x * PX, CY - y * PX];

function polyPath(ctx, pts) {
  ctx.beginPath();
  pts.forEach(([x, y], i) => { const [px, py] = P(x, y); i ? ctx.lineTo(px, py) : ctx.moveTo(px, py); });
  ctx.closePath();
}
function zoneColor(level, pulse) {
  if (level === "NGUY HIEM") return `rgba(239,68,68,${0.28 + 0.2 * pulse})`;
  if (level === "CANH BAO") return "rgba(245,158,11,0.26)";
  return "rgba(56,189,248,0.10)";
}
function drawCockpit() {
  const now = performance.now(), dt = (now - lastFrameT) / 1000; lastFrameT = now;
  const c = S.cockpit, ego = c.ego, pulse = (Math.sin(now / 120) + 1) / 2, blink = Math.floor(now / 400) % 2 === 0;
  laneOffset = (laneOffset + ego.speed_kmh / 3.6 * dt * PX * (auto ? 1 : 0)) % (PX * 6);
  cx.clearRect(0, 0, CW, CH);
  cx.fillStyle = "#0a1020"; cx.fillRect(0, 0, CW, CH);
  // mặt đường 3 làn
  const [rx0] = P(-5.25, 0), [rx1] = P(5.25, 0);
  cx.fillStyle = "#141c2f"; cx.fillRect(rx0, 0, rx1 - rx0, CH);
  cx.strokeStyle = "#475569"; cx.lineWidth = 2;
  [rx0, rx1].forEach(x => { cx.beginPath(); cx.moveTo(x, 0); cx.lineTo(x, CH); cx.stroke(); });
  cx.strokeStyle = "#334155"; cx.lineWidth = 2; cx.setLineDash([22, 22]); cx.lineDashOffset = -laneOffset;
  [-1.75, 1.75].forEach(x => { const [px] = P(x, 0); cx.beginPath(); cx.moveTo(px, 0); cx.lineTo(px, CH); cx.stroke(); });
  cx.setLineDash([]);
  // vùng cảnh báo / điểm mù
  const d = c.dirs;
  cx.fillStyle = zoneColor(d.left.level, pulse);
  polyPath(cx, [[-0.95, 2], [-4.8, 4], [-5.2, -4], [-4.6, -12], [-0.95, -12]]); cx.fill();
  cx.fillStyle = zoneColor(d.right.level, pulse);
  polyPath(cx, [[0.95, 2], [4.8, 4], [5.2, -4], [4.6, -12], [0.95, -12]]); cx.fill();
  cx.fillStyle = zoneColor(d.front.level, pulse);
  polyPath(cx, [[-1.8, 2.4], [1.8, 2.4], [4.2, 29], [-4.2, 29]]); cx.fill();
  cx.fillStyle = zoneColor(d.rear.level, pulse);
  polyPath(cx, [[-1.8, -2.4], [1.8, -2.4], [4.2, -23], [-4.2, -23]]); cx.fill();
  // viền hướng đang chọn
  cx.strokeStyle = "rgba(56,189,248,.8)"; cx.lineWidth = 1.5; cx.setLineDash([5, 4]);
  const sel = {front: [[-1.8, 2.4], [1.8, 2.4], [4.2, 29], [-4.2, 29]], rear: [[-1.8, -2.4], [1.8, -2.4], [4.2, -23], [-4.2, -23]],
    left: [[-0.95, 2], [-4.8, 4], [-5.2, -4], [-4.6, -12], [-0.95, -12]], right: [[0.95, 2], [4.8, 4], [5.2, -4], [4.6, -12], [0.95, -12]]}[ego.active_dir];
  polyPath(cx, sel); cx.stroke(); cx.setLineDash([]);

  // các vật xung quanh (ưu tiên vẽ nhãn của vật nguy hiểm trước, tránh chồng chữ)
  const labels = [];
  c.objects.slice().sort((a, b) => b.risk - a.risk).forEach(o => {
    const [px, py] = P(o.x, o.y);
    if (py < -20 || py > CH + 20) return;
    const col = o.level === "NGUY HIEM" ? "#ef4444" : (o.level === "CANH BAO" ? "#f59e0b" : "#7b8cab");
    const w = Math.max(6, o.w * PX), l = Math.max(6, o.l * PX);
    cx.fillStyle = col; cx.strokeStyle = o.live ? "#38bdf8" : "rgba(255,255,255,.5)"; cx.lineWidth = o.live ? 2.5 : 1;
    if (o.kind === "nguoi di bo") { cx.beginPath(); cx.arc(px, py, 5.5, 0, 7); cx.fill(); cx.stroke(); }
    else { rr(px - w / 2, py - l / 2, w, l, 4); cx.fill(); cx.stroke(); }
    if (o.level !== "AN TOAN" || o.live || o.dist < 12) {
      cx.font = "bold 11px Segoe UI, sans-serif"; cx.textAlign = "center";
      const txt = `${o.label} ${o.dist.toFixed(1)}m`, tw = cx.measureText(txt).width, ly = py - l / 2 - 6;
      const clash = labels.some(b => Math.abs(b.y - ly) < 12 && Math.abs(b.x - px) < (b.w + tw) / 2);
      if (!clash) { labels.push({x: px, y: ly, w: tw}); cx.fillStyle = "#e5ecf8"; cx.fillText(txt, px, ly); }
    }
  });
  // xe của mình
  const [ex, ey] = P(0, 0), ew = 1.9 * PX, el = 4.5 * PX;
  cx.fillStyle = "#f8fafc"; cx.strokeStyle = ego.signal ? "#fb923c" : "#cbd5e1"; cx.lineWidth = 3;
  rr(ex - ew / 2, ey - el / 2, ew, el, 8); cx.fill(); cx.stroke();
  cx.fillStyle = "#0b1224"; rr(ex - ew / 2 + 3, ey - el / 2 + 10, ew - 6, el - 24, 6); cx.fill();
  if (ego.signal && blink) {
    cx.fillStyle = "#fb923c"; const sx = ego.signal > 0 ? ex + ew / 2 + 4 : ex - ew / 2 - 4;
    [ey - el / 2 + 4, ey + el / 2 - 4].forEach(y => { cx.beginPath(); cx.arc(sx, y, 4, 0, 7); cx.fill(); });
  }
  cx.fillStyle = "#94a3b8"; cx.font = "10px Segoe UI"; cx.textAlign = "left";
  cx.fillText("Trước ▲", 6, 14); cx.textAlign = "right"; cx.fillText("▼ Sau", CW - 6, CH - 8);
}
function rr(x, y, w, h, r) {
  cx.beginPath(); cx.moveTo(x + r, y); cx.arcTo(x + w, y, x + w, y + h, r); cx.arcTo(x + w, y + h, x, y + h, r);
  cx.arcTo(x, y + h, x, y, r); cx.arcTo(x, y, x + w, y, r); cx.closePath();
}

/* ---------------------------------------------------------------- bản đồ Edge–Cloud */
function drawMap() {
  const cvm = $("mapCanvas"), g = cvm.getContext("2d"), W = cvm.width, H = cvm.height, L = S.road_len;
  const sx = x => 30 + (x / L) * (W - 60);
  g.clearRect(0, 0, W, H); g.fillStyle = "#0a1020"; g.fillRect(0, 0, W, H);
  const roadY = 215;
  g.fillStyle = "#18233b"; g.fillRect(20, roadY - 26, W - 40, 52);
  g.strokeStyle = "#334155"; g.setLineDash([14, 12]); g.beginPath(); g.moveTo(20, roadY); g.lineTo(W - 20, roadY); g.stroke(); g.setLineDash([]);
  const spacing = S.params.rsu_spacing;
  // vùng phủ sóng + RSU
  S.rsus.forEach(r => {
    const x = sx(r.x), rad = (spacing * 0.62 / L) * (W - 60);
    g.fillStyle = "rgba(56,189,248,.06)"; g.strokeStyle = "rgba(56,189,248,.35)";
    g.beginPath(); g.arc(x, roadY, rad, Math.PI, 0); g.fill(); g.stroke();
    const load = (r.busy + r.queue) / r.cores, col = load < 1 ? "#22c55e" : (load < 2 ? "#f59e0b" : "#ef4444");
    g.fillStyle = "#cbd5e1"; g.fillRect(x - 3, roadY - 70, 6, 44);               // cột
    g.fillStyle = col; g.beginPath(); g.moveTo(x, roadY - 94); g.lineTo(x - 12, roadY - 70); g.lineTo(x + 12, roadY - 70); g.fill();
    g.fillStyle = "#e5ecf8"; g.font = "bold 12px Segoe UI"; g.textAlign = "center"; g.fillText(r.name, x, roadY - 100);
    // thanh hàng đợi
    const bars = Math.min(10, r.busy + r.queue);
    for (let i = 0; i < bars; i++) { g.fillStyle = i < r.busy ? "#38bdf8" : "#f59e0b"; g.fillRect(x - 25 + i * 5, roadY - 130 - 0, 4, 12); }
    g.fillStyle = "#8da0c0"; g.font = "11px Segoe UI";
    g.fillText(r.cache.map(c => c === "yolo" ? "YOLO" : "RADAR").join("+") || "—", x, roadY + 44);
  });
  // liên kết xe -> RSU đang xử lý
  const veh = Object.fromEntries(S.vehicles.map(v => [v.id, v]));
  S.links.forEach(l => {
    const v = veh[l.vid], r = S.rsus[l.rsu]; if (!v || !r) return;
    g.strokeStyle = l.vid === S.cockpit.ego.follow ? "rgba(56,189,248,.8)" : "rgba(148,163,184,.25)";
    g.lineWidth = l.vid === S.cockpit.ego.follow ? 2 : 1;
    g.beginPath(); g.moveTo(sx(v.x), roadY); g.quadraticCurveTo((sx(v.x) + sx(r.x)) / 2, roadY - 60, sx(r.x), roadY - 70); g.stroke();
  });
  g.lineWidth = 1;
  S.vehicles.forEach(v => {
    const me = v.id === S.cockpit.ego.follow, x = sx(v.x), y = roadY + (v.id % 2 ? 10 : -10);
    g.fillStyle = me ? "#38bdf8" : "#94a3b8"; g.fillRect(x - (me ? 7 : 5), y - 4, me ? 14 : 10, 8);
    if (me) { g.fillStyle = "#38bdf8"; g.font = "bold 11px Segoe UI"; g.textAlign = "center"; g.fillText("#" + v.id, x, y + 20); }
  });
  g.fillStyle = "#8da0c0"; g.font = "12px Segoe UI"; g.textAlign = "left";
  g.fillText(`Đường vòng dài ${Math.round(L)} m • ${S.rsus.length} RSU cách nhau ${spacing} m • xanh dương = đang chạy, cam = đang chờ • chữ dưới RSU = service đang cache`, 20, H - 10);
}
function drawRsuTable() {
  const rows = S.rsus.map(r => `<tr><td>${r.name}</td><td>${r.queue}</td><td>${r.busy}/${r.cores}</td>
    <td>${r.cache.join(", ") || "—"}</td><td>${r.served}</td><td>${r.misses}</td><td>×${r.speed}</td></tr>`).join("");
  $("rsuTable").innerHTML = `<table><tr><th>RSU</th><th>Hàng đợi</th><th>Đang chạy</th><th>Cache</th><th>Đã phục vụ</th><th>Miss cache</th><th>Tốc độ</th></tr>${rows}</table>`;
}

/* ---------------------------------------------------------------- DAG & độ trễ */
function node(g, x, y, w, h, title, lines, color, dim) {
  g.globalAlpha = dim ? 0.3 : 1;
  g.fillStyle = "#111a2e"; g.strokeStyle = color; g.lineWidth = 2;
  g.beginPath(); g.roundRect(x, y, w, h, 10); g.fill(); g.stroke();
  g.fillStyle = color; g.font = "bold 14px Segoe UI"; g.textAlign = "left"; g.fillText(title, x + 12, y + 22);
  g.fillStyle = "#cbd5e1"; g.font = "12px Segoe UI";
  lines.forEach((t, i) => g.fillText(t, x + 12, y + 42 + i * 16));
  g.globalAlpha = 1;
}
function arrow(g, x1, y1, x2, y2, dim) {
  g.globalAlpha = dim ? 0.25 : 1; g.strokeStyle = "#64748b"; g.lineWidth = 2;
  g.beginPath(); g.moveTo(x1, y1); g.lineTo(x2, y2); g.stroke();
  const a = Math.atan2(y2 - y1, x2 - x1);
  g.beginPath(); g.moveTo(x2, y2); g.lineTo(x2 - 9 * Math.cos(a - 0.4), y2 - 9 * Math.sin(a - 0.4));
  g.lineTo(x2 - 9 * Math.cos(a + 0.4), y2 - 9 * Math.sin(a + 0.4)); g.fill(); g.globalAlpha = 1;
}
function drawDag() {
  const d = S.cockpit.ego.active_dir, st = S.cockpit.dirs[d], r = st.result;
  $("dagTitle").textContent = `DAG khung hình camera ${DIRS[d]}` + (st.live ? " (camera thực tế)" : "");
  const g = $("dagCanvas").getContext("2d"), W = 1000, H = 275;
  g.clearRect(0, 0, W, H); g.fillStyle = "#0a1020"; g.fillRect(0, 0, W, H);
  if (!r) { g.fillStyle = "#8da0c0"; g.font = "14px Segoe UI"; g.fillText("Chưa có khung hình nào. Bấm Step hoặc Chạy Auto.", 30, 120); return; }
  const early = r.early, ms = v => v.toFixed(0) + " ms";
  node(g, 20, 85, 160, 80, "S1 • Early-exit", ["Trên xe", ms(r.s1_ms), early ? "→ THOÁT SỚM" : "→ có vật, gửi RSU"], "#38bdf8", false);
  arrow(g, 180, 110, 270, 62, early); arrow(g, 180, 140, 270, 192, early);
  const sv = (t, s, c) => early ? ["—"] : [`RSU S${s.rsu} (${s.hops} chặng)`, `mạng ${ms(s.net_ms)} • chờ ${ms(s.wait_ms)}`, `chạy ${ms(s.exec_ms)} • nạp ${ms(s.load_ms)}`];
  node(g, 270, 20, 250, 84, "S2 • YOLO (camera)", sv("S2", r.s2), "#a78bfa", early);
  node(g, 270, 150, 250, 84, "S3 • Radar", sv("S3", r.s3), "#34d399", early);
  arrow(g, 520, 62, 610, 110, early); arrow(g, 520, 192, 610, 140, early);
  node(g, 610, 85, 190, 80, "S4 • Rủi ro lai", early ? ["—"] : [`TTC + MLP @ S${r.s4.rsu}`, `chờ ${ms(r.s4.wait_ms)} • chạy ${ms(r.s4.exec_ms)}`], "#f59e0b", early);
  arrow(g, 800, 125, 850, 125, false);
  const lv = r.e2e > S.params.deadline ? "#ef4444" : "#22c55e";
  node(g, 850, 85, 135, 80, "Cảnh báo", [`E2E ${r.e2e.toFixed(3)} s`, r.e2e > S.params.deadline ? "TRỄ HẠN CHÓT" : "đúng hạn", r.handover ? "có handover" : ""], lv, false);
  g.fillStyle = "#8da0c0"; g.font = "12px Segoe UI";
  g.fillText(early ? "S1 thấy không có đối tượng trong phạm vi cảnh báo → không tốn băng thông và RSU." :
    "Thời gian mỗi nút = mạng (lên + chặng backhaul) + chờ hàng đợi + chạy + nạp service nếu thiếu cache.", 20, 266);
}
function drawHist() {
  const g = $("histCanvas").getContext("2d"), W = 1000, H = 190, h = S.history, DL = S.params.deadline;
  g.clearRect(0, 0, W, H); g.fillStyle = "#0a1020"; g.fillRect(0, 0, W, H);
  const ymax = Math.max(DL * 1.2, ...h.filter(p => !p.early).map(p => p.e2e * 1.1), 0.5), m = {l: 46, r: 12, t: 12, b: 24};
  const X = i => m.l + (i / Math.max(1, h.length - 1)) * (W - m.l - m.r), Y = v => H - m.b - (v / ymax) * (H - m.t - m.b);
  g.strokeStyle = "#1f2d4a"; g.fillStyle = "#8da0c0"; g.font = "11px Segoe UI"; g.textAlign = "right"; g.lineWidth = 1;
  for (let i = 0; i <= 4; i++) { const v = ymax * i / 4; g.beginPath(); g.moveTo(m.l, Y(v)); g.lineTo(W - m.r, Y(v)); g.stroke(); g.fillText(v.toFixed(2) + "s", m.l - 6, Y(v) + 4); }
  g.strokeStyle = "#ef4444"; g.setLineDash([6, 5]); g.beginPath(); g.moveTo(m.l, Y(DL)); g.lineTo(W - m.r, Y(DL)); g.stroke(); g.setLineDash([]);
  g.strokeStyle = "#38bdf8"; g.lineWidth = 2; g.beginPath(); let first = true;
  h.forEach((p, i) => { if (p.early) return; first ? g.moveTo(X(i), Y(p.e2e)) : g.lineTo(X(i), Y(p.e2e)); first = false; }); g.stroke();
  h.forEach((p, i) => { g.fillStyle = p.early ? "#64748b" : (p.e2e > DL ? "#ef4444" : "#38bdf8"); g.beginPath(); g.arc(X(i), Y(p.e2e), p.early ? 2 : 2.5, 0, 7); g.fill(); });
  g.fillStyle = "#8da0c0"; g.textAlign = "left"; g.fillText("chấm xám = thoát sớm (S1)", m.l, H - 6);
}

/* ---------------------------------------------------------------- camera thực tế */
const video = $("video"), still = $("still"), ov = $("overlay"), octx = ov.getContext("2d"), grab = document.createElement("canvas");

function camShow(mode) {                // "video" | "still" | "none"
  video.style.display = mode === "video" ? "block" : "none";
  still.style.display = mode === "still" ? "block" : "none";
  $("camPlaceholder").style.display = mode === "none" ? "flex" : "none";
}
$("btnCam").onclick = async () => {
  if (camRunning) return stopCam();
  try {
    camStream = await navigator.mediaDevices.getUserMedia({video: {facingMode: "environment", width: {ideal: 640}}, audio: false});
  } catch (e) { $("camInfo").textContent = "Không mở được camera: " + e.message; return; }
  video.srcObject = camStream; await video.play();
  stillMode = false; camRunning = true; camShow("video");
  $("btnCam").textContent = "Tắt Camera";
  if (!auto) setAuto(true);               // camera chạy theo thời gian thực nên mô phỏng cũng phải chạy
  sizeOverlay(); camLoop();
};
function stopCam() {
  camRunning = false; clearTimeout(camTimer);
  if (camStream) camStream.getTracks().forEach(t => t.stop());
  camStream = null; video.srcObject = null; camInfo = null; octx.clearRect(0, 0, ov.width, ov.height);
  camShow(stillMode ? "still" : "none"); $("btnCam").textContent = "Bật Camera"; $("camInfo").textContent = "Camera đang tắt";
  renderCamPanel();
}
function sizeOverlay() { const b = $("camBox").getBoundingClientRect(); ov.width = b.width; ov.height = b.height; }
window.addEventListener("resize", () => { if (camRunning || stillMode) sizeOverlay(); });

async function sendFrame(srcEl, w, h, track) {
  grab.width = 480; grab.height = Math.round(480 * h / w);
  grab.getContext("2d").drawImage(srcEl, 0, 0, grab.width, grab.height);
  const blob = await new Promise(res => grab.toBlob(res, "image/jpeg", 0.75));
  const q = new URLSearchParams({direction: S.cockpit.ego.active_dir, track: track ? 1 : 0, imgsz: $("imgsz").value, conf: $("conf").value});
  const r = await fetch("/api/detect?" + q, {method: "POST", body: blob});
  return r.json();
}
async function camLoop() {
  if (!camRunning) return;
  if (!camBusy && video.videoWidth) {
    camBusy = true;
    try { camInfo = await sendFrame(video, video.videoWidth, video.videoHeight, true); drawOverlay(); renderCamPanel(); }
    catch (e) { console.error(e); } finally { camBusy = false; }
  }
  camTimer = setTimeout(camLoop, 120);
}
$("fileImg").onchange = e => {
  const f = e.target.files[0]; if (!f) return;
  if (camRunning) stopCam();
  still.onload = () => { stillMode = true; camShow("still"); sizeOverlay(); runStill(); };
  still.src = URL.createObjectURL(f); e.target.value = "";
};
async function runStill() {
  if (!still.naturalWidth) return;
  try { camInfo = await sendFrame(still, still.naturalWidth, still.naturalHeight, false); drawOverlay(); renderCamPanel(); await control({}); }
  catch (e) { console.error(e); }
}
function drawOverlay() {
  octx.clearRect(0, 0, ov.width, ov.height);
  if (!camInfo || !camInfo.detections) return;
  camInfo.detections.forEach(d => {
    const [x1, y1, x2, y2] = d.bbox, X = x1 * ov.width, Y = y1 * ov.height, w = (x2 - x1) * ov.width, h = (y2 - y1) * ov.height, col = LV[d.level].c;
    octx.strokeStyle = col; octx.lineWidth = 3; octx.strokeRect(X, Y, w, h);
    const t = `${d.label} ${(d.conf * 100).toFixed(0)}% • ${d.dist.toFixed(2)}m`;
    octx.font = "bold 13px Segoe UI"; const tw = octx.measureText(t).width + 10;
    octx.fillStyle = col; octx.fillRect(X, Math.max(0, Y - 20), tw, 20);
    octx.fillStyle = "#fff"; octx.fillText(t, X + 5, Math.max(14, Y - 6));
  });
}
function renderCamPanel() {
  const el = $("camPanel"), c = S ? S.cockpit : null;
  if (camInfo && (camRunning || stillMode)) {
    $("camInfo").textContent = `YOLO (${camInfo.model}, imgsz=${camInfo.imgsz}) | ${camInfo.early_exit ? "S1 bỏ qua YOLO" : camInfo.yolo_ms.toFixed(0) + " ms"}`;
    const lv = LV[camInfo.level];
    const head = camInfo.level === "AN TOAN" ? "AN TOÀN" : `NHÁY ĐÈN: ${camInfo.direction_vn}`;
    const top = camInfo.detections.slice().sort((a, b) => b.risk - a.risk)[0];
    const list = camInfo.detections.map(d => `<div class="row">• <b>${d.label}</b> (${(d.conf * 100).toFixed(0)}%) | ${d.pos} | ~${d.dist.toFixed(2)}m | TTC ${fmtTtc(d.ttc)} | Risk ${(d.risk * 100).toFixed(1)}%</div>`).join("") || `<div class="row dim">${camInfo.early_exit ? "S1: không có chuyển động trong phạm vi → thoát sớm, không chạy YOLO." : "Không phát hiện phương tiện/người."}</div>`;
    el.innerHTML = `<h3 class="${lv.txt}">${head}</h3>
      <div class="row">Xử lý tại: <b>${camInfo.rsu_name || "trên xe (thoát sớm)"}</b> (Hybrid (TTC + MLP))</div>
      <div class="row">TTC: ${top ? fmtTtc(top.ttc) : "∞"} | AI Risk: <b>${top ? (top.risk * 100).toFixed(1) : "0.0"}%</b></div>
      <div class="row">Pipeline AI (S2+S4): <b>${camInfo.pipeline_ms.toFixed(0)} ms</b> | Tổng E2E: <b class="${camInfo.e2e_s > S.params.deadline ? "lv-danger" : "lv-safe"}">${camInfo.e2e_s.toFixed(2)} s</b></div>
      <hr><div class="row"><b>Phương tiện phát hiện:</b></div>${list}`;
  } else if (c) {
    const d = c.ego.active_dir, st = c.dirs[d], r = st.result, lv = LV[st.level];
    $("camInfo").textContent = "Camera đang tắt (đang xem dữ liệu mô phỏng)";
    el.innerHTML = `<h3 class="${lv.txt}">${st.level === "AN TOAN" ? "AN TOÀN" : "NHÁY ĐÈN: " + DIRS[d]}</h3>
      <div class="row dim">Đang hiển thị camera mô phỏng hướng ${DIRS[d]}.</div>
      <div class="row">${r ? (r.early ? "S1: thoát sớm (không có vật trong phạm vi)" : `Xử lý tại: <b>S${r.rsu}</b> (Hybrid (TTC + MLP))`) : "—"}</div>
      <div class="row">${st.top ? `TTC ${fmtTtc(st.top.ttc)} | AI Risk <b>${(st.top.risk * 100).toFixed(1)}%</b>` : "TTC ∞ | AI Risk 0%"}</div>
      <div class="row">${r ? `Pipeline AI (S2+S4): <b>${(r.pipeline_ms || 0).toFixed(0)} ms</b> | Tổng E2E: <b>${r.e2e.toFixed(3)} s</b>` : ""}</div>
      <hr><div class="row dim">Bật camera hoặc tải ảnh để thay dữ liệu mô phỏng bằng nhận diện YOLO thật.</div>`;
  }
}

/* ---------------------------------------------------------------- khởi động */
(async function init() {
  camShow("none");
  try { S = await api("/api/state"); fillFollow(); $("algo").value = S.requested_algo; $("nveh").value = S.params.n_vehicles;
    $("speed").value = S.params.speed_kmh; $("rsu").value = S.params.rsu_spacing; render(); }
  catch (e) { $("notice").hidden = false; $("notice").textContent = "Không kết nối được máy chủ Python: " + e.message; }
  (function loop() { if (S && !auto) drawCockpit(); requestAnimationFrame(loop); })();
})();
