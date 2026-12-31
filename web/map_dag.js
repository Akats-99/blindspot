"use strict";
/* Bản đồ Edge–Cloud, DAG và biểu đồ độ trễ */
/* ---------------------------------------------------------------- bản đồ Edge–Cloud */
function drawMap() {
  const cvm = $("mapCanvas"), g = cvm.getContext("2d"), W = cvm.width, H = cvm.height, L = S.road_len;
  const sx = x => 30 + (x / L) * (W - 60);
  g.clearRect(0, 0, W, H); g.fillStyle = "#0a1020"; g.fillRect(0, 0, W, H);
  const roadY = 245, cl = S.cloud || {enabled: false};
  const cloudX = W / 2, cloudY = 38;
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
    g.fillText(r.cache.map(c => c === "yolo" ? "YOLO" : "RADAR").join("+") || "—", x, roadY + 66);
  });
  // liên kết xe -> RSU đang xử lý
  const veh = Object.fromEntries(S.vehicles.map(v => [v.id, v]));
  S.links.forEach(l => {
    const v = veh[l.vid], r = l.rsu < 0 ? null : S.rsus[l.rsu]; if (!v) return;
    if (l.rsu < 0) {      // việc được đẩy lên Cloud
      if (!cl.enabled) return;
      g.strokeStyle = l.vid === S.cockpit.ego.follow ? "rgba(192,132,252,.9)" : "rgba(192,132,252,.22)";
      g.lineWidth = l.vid === S.cockpit.ego.follow ? 2 : 1;
      g.beginPath(); g.moveTo(sx(v.x), roadY); g.quadraticCurveTo((sx(v.x) + cloudX) / 2, roadY - 150, cloudX, cloudY + 26); g.stroke();
      return;
    }
    if (!r) return;
    g.strokeStyle = l.vid === S.cockpit.ego.follow ? "rgba(56,189,248,.8)" : "rgba(148,163,184,.25)";
    g.lineWidth = l.vid === S.cockpit.ego.follow ? 2 : 1;
    g.beginPath(); g.moveTo(sx(v.x), roadY); g.quadraticCurveTo((sx(v.x) + sx(r.x)) / 2, roadY - 60, sx(r.x), roadY - 70); g.stroke();
  });
  g.lineWidth = 1;
  drawCloud(g, cl, cloudX, cloudY, sx);
  S.vehicles.forEach(v => {
    const me = v.id === S.cockpit.ego.follow, x = sx(v.x), y = roadY + (v.id % 2 ? 10 : -10);
    g.fillStyle = me ? "#38bdf8" : (v.stopped ? "#f87171" : "#94a3b8"); g.fillRect(x - (me ? 7 : 5), y - 4, me ? 14 : 10, 8);
    if (v.stopped) { g.fillStyle = "#fff"; g.font = "bold 8px Segoe UI"; g.textAlign = "center"; g.fillText("P", x, y + 3); }
    if (me) { g.fillStyle = "#38bdf8"; g.font = "bold 11px Segoe UI"; g.textAlign = "center"; g.fillText("#" + v.id, x, y + 20); }
  });
  drawOthers(g, sx, roadY);
  g.fillStyle = "#8da0c0"; g.font = "12px Segoe UI"; g.textAlign = "left";
  g.fillText("Ô tô: xám = đang chạy, đỏ P = đứng yên • chấm vàng = xe máy • vòng đôi xanh lá = xe đạp • hình người hồng = đi bộ (3 loại này không nối RSU)", 20, H - 28);
  g.fillText(`Đường vòng dài ${Math.round(L)} m • ${S.rsus.length} RSU cách nhau ${spacing} m • xanh dương = đang chạy, cam = đang chờ • tím = Cloud (+n = lõi được cấp thêm)`, 20, H - 10);
}
function drawOthers(g, sx, roadY) {             // không có đường nối tới RSU
  g.fillStyle = "#111827"; g.fillRect(20, roadY + 28, $("mapCanvas").width - 40, 18);   // vỉa hè
  (S.others || []).forEach((o, i) => {
    const x = sx(o.x);
    if (o.kind === "moto") { g.fillStyle = "#fbbf24"; g.beginPath(); g.ellipse(x, roadY + 20, 5, 3, 0, 0, 7); g.fill(); }
    else if (o.kind === "bike") {
      g.strokeStyle = "#4ade80"; g.lineWidth = 1.5;
      [-4, 4].forEach(dx => { g.beginPath(); g.arc(x + dx, roadY - 20, 3, 0, 7); g.stroke(); });
      g.beginPath(); g.moveTo(x - 4, roadY - 20); g.lineTo(x, roadY - 24); g.lineTo(x + 4, roadY - 20); g.stroke(); g.lineWidth = 1;
    } else {
      g.strokeStyle = g.fillStyle = "#f472b6"; g.lineWidth = 1.5;
      g.beginPath(); g.arc(x, roadY + 32, 2.5, 0, 7); g.fill();
      g.beginPath(); g.moveTo(x, roadY + 34); g.lineTo(x, roadY + 40); g.lineTo(x - 3, roadY + 45); g.moveTo(x, roadY + 40); g.lineTo(x + 3, roadY + 45); g.stroke(); g.lineWidth = 1;
    }
  });
}
function drawCloud(g, cl, cx0, cy, sx) {
  if (!cl.enabled) {
    g.fillStyle = "#475569"; g.font = "12px Segoe UI"; g.textAlign = "center"; g.fillText("Cloud: tắt", cx0, cy + 4); return;
  }
  // đường nối Cloud -> từng RSU (sáng lên khi vừa cấp lõi / đẩy model)
  const ev = {}; (cl.events || []).forEach(e => { ev[e.rsu] = e.kind; });
  S.rsus.forEach(r => {
    const k = ev[r.idx], x = sx(r.x);
    g.strokeStyle = k === "grant" ? "#c084fc" : k === "push" ? "#38bdf8" : k === "revoke" ? "#f59e0b" : "rgba(148,163,184,.18)";
    g.lineWidth = k ? 2.5 : 1; g.setLineDash(k ? [] : [4, 5]);
    g.beginPath(); g.moveTo(cx0, cy + 22); g.lineTo(x, 245 - 100); g.stroke();
    if (r.extra > 0) { g.fillStyle = "#c084fc"; g.font = "bold 11px Segoe UI"; g.textAlign = "left"; g.fillText("+" + r.extra, x + 14, 245 - 84); }
  });
  g.setLineDash([]); g.lineWidth = 1;
  // biểu tượng đám mây
  g.fillStyle = "#1e1b3a"; g.strokeStyle = "#c084fc"; g.lineWidth = 2; g.beginPath();
  g.arc(cx0 - 26, cy + 4, 14, Math.PI * .5, Math.PI * 1.5); g.arc(cx0 - 6, cy - 10, 17, Math.PI, Math.PI * 2);
  g.arc(cx0 + 20, cy - 2, 14, Math.PI * 1.2, Math.PI * .5); g.closePath(); g.fill(); g.stroke(); g.lineWidth = 1;
  g.fillStyle = "#e9d5ff"; g.font = "bold 13px Segoe UI"; g.textAlign = "center"; g.fillText("CLOUD", cx0 - 3, cy + 2);
  g.fillStyle = "#8da0c0"; g.font = "11px Segoe UI";
  g.fillText(`${cl.busy + cl.queue}/${cl.cores} lõi • kho cấp phát ${cl.pool}/${cl.pool_total} • WAN ${cl.wan_ms} ms`, cx0, cy + 30);
}
const sec = v => v == null ? "—" : v.toFixed(3) + " s";
function drawRsuTable() {
  syncTraffic();
  const cl = S.cloud || {enabled: false};
  const cloudRow = cl.enabled ? `<tr><td>Cloud</td><td>${cl.queue}</td><td>${cl.busy}/${cl.cores}</td><td>${cl.cache.join(", ")}</td><td>${cl.served}</td><td>0</td><td>×${cl.speed}</td>
    <td>${sec(cl.resp_avg)}</td><td>${sec(cl.resp_last)}</td><td>${sec(cl.resp_max)}</td></tr>` : "";
  const rows = S.rsus.map(r => `<tr><td>${r.name}</td><td>${r.queue}</td><td>${r.busy}/${r.cores}${r.extra ? ` <span class="dim">(+${r.extra} Cloud)</span>` : ""}</td>
    <td>${r.cache.join(", ") || "—"}</td><td>${r.served}</td><td>${r.misses}</td><td>×${r.speed}</td><td>${sec(r.resp_avg)}</td><td>${sec(r.resp_last)}</td><td>${sec(r.resp_max)}</td></tr>`).join("");
  $("rsuTable").innerHTML = `<table><tr><th>RSU</th><th>Hàng đợi</th><th>Đang chạy</th><th>Cache</th><th>Đã phục vụ</th><th>Miss cache</th><th>Tốc độ</th><th>Trả về TB</th><th>Lần cuối</th><th>Chậm nhất</th></tr>${rows}${cloudRow}</table>`;
}
const TRAFFIC = {tStopped: "stopped_pct", tMoto: "n_moto", tBike: "n_bike", tPed: "n_ped"};
function syncTraffic() {                                   // đổ giá trị từ server vào ô, trừ ô đang gõ
  Object.entries(TRAFFIC).forEach(([id, k]) => { if (document.activeElement !== $(id) && S.traffic) $(id).value = S.traffic[k]; });
}
Object.entries(TRAFFIC).forEach(([id, k]) => {
  $(id).onchange = () => { const v = $(id).value; $(id).blur(); if (v !== "") control({[k]: +v}); };
});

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
  const sv = (t, s, c) => early ? ["—"] : [s.cloud ? `CLOUD (qua RSU S${s.rsu}, WAN)` : `RSU S${s.rsu} (${s.hops} chặng)`, `mạng ${ms(s.net_ms)} • chờ ${ms(s.wait_ms)}`, `chạy ${ms(s.exec_ms)} • nạp ${ms(s.load_ms)}`];
  node(g, 270, 20, 250, 84, "S2 • YOLO (camera)", sv("S2", r.s2), "#a78bfa", early);
  node(g, 270, 150, 250, 84, "S3 • Radar", sv("S3", r.s3), "#34d399", early);
  arrow(g, 520, 62, 610, 110, early); arrow(g, 520, 192, 610, 140, early);
  node(g, 610, 85, 190, 80, "S4 • Rủi ro lai", early ? ["—"] : [`TTC + MLP @ ${r.s4.cloud ? "Cloud" : "S" + r.s4.rsu}`, `chờ ${ms(r.s4.wait_ms)} • chạy ${ms(r.s4.exec_ms)}`], "#f59e0b", early);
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
