"use strict";
/* Vẽ buồng lái (đường, 2 cánh, vật xung quanh) */
/* ---------------------------------------------------------------- buồng lái */
const cv = $("cockpit"), cx = cv.getContext("2d");
const CW = cv.width, CH = cv.height, PX = 9, CY = CH * 0.56;
const P = (x, y) => [CW / 2 + x * PX, CY - y * PX];

function polyPath(ctx, pts) {
  ctx.beginPath();
  pts.forEach(([x, y], i) => { const [px, py] = P(x, y); i ? ctx.lineTo(px, py) : ctx.moveTo(px, py); });
  ctx.closePath();
}
function zoneColor(level, pulse, k = 1) {       // k: độ đậm (ô "Đậm")
  const a = v => Math.min(0.95, v * k).toFixed(3);
  if (level === "NGUY HIEM") return `rgba(239,68,68,${a(0.28 + 0.2 * pulse)})`;
  if (level === "CANH BAO") return `rgba(245,158,11,${a(0.26)})`;
  return `rgba(56,189,248,${a(0.10)})`;
}
const wingStyle = () => $("wingStyle").value, wingK = () => +$("wingAlpha").value;
function inPoly(x, y, poly) {                      // đa giác lồi, thứ tự bất kỳ
  let pos = 0, neg = 0;
  for (let i = 0; i < poly.length; i++) {
    const [ax, ay] = poly[i], [bx, by] = poly[(i + 1) % poly.length], cr = (bx - ax) * (y - ay) - (by - ay) * (x - ax);
    if (cr > 0) pos++; else if (cr < 0) neg++;
  }
  return pos === 0 || neg === 0;
}
function glow(px, py, r, col) {                    // quầng sáng quanh vật đang nằm trong góc mù
  const g = cx.createRadialGradient(px, py, 2, px, py, r);
  g.addColorStop(0, col); g.addColorStop(1, "rgba(0,0,0,0)");
  cx.fillStyle = g; cx.beginPath(); cx.arc(px, py, r, 0, 7); cx.fill();
}
function drawCockpit() {
  const now = performance.now(), dt = (now - lastFrameT) / 1000; lastFrameT = now;
  const c = S.cockpit, ego = c.ego, pulse = (Math.sin(now / 120) + 1) / 2, blink = Math.floor(now / 400) % 2 === 0;
  laneOffset = (laneOffset + ego.speed_kmh / 3.6 * dt * PX * (auto ? 1 : 0)) % (PX * 6);
  cx.clearRect(0, 0, CW, CH);
  cx.fillStyle = "#0a1020"; cx.fillRect(0, 0, CW, CH);
  // mặt đường 3 làn + dải đỗ xe + vỉa hè (theo vị trí xe mình trên đường)
  const R = c.road, [rx0] = P(R.road_l, 0), [rx1] = P(R.road_r, 0), [cx0] = P(R.curb_l, 0), [cx1] = P(R.curb_r, 0);
  cx.fillStyle = "#101828"; cx.fillRect(cx0, 0, cx1 - cx0, CH);            // dải đỗ xe
  cx.fillStyle = "#141c2f"; cx.fillRect(rx0, 0, rx1 - rx0, CH);            // lòng đường
  cx.fillStyle = "#1f2937"; cx.fillRect(0, 0, cx0, CH); cx.fillRect(cx1, 0, CW - cx1, CH);   // vỉa hè
  cx.strokeStyle = "#64748b"; cx.lineWidth = 2;
  [cx0, cx1].forEach(x => { cx.beginPath(); cx.moveTo(x, 0); cx.lineTo(x, CH); cx.stroke(); });
  cx.strokeStyle = "#475569"; cx.lineWidth = 1.5; cx.setLineDash([22, 22]); cx.lineDashOffset = -laneOffset;
  [rx0, rx1, ...R.lane_lines.map(x => P(x, 0)[0])].forEach(x => { cx.beginPath(); cx.moveTo(x, 0); cx.lineTo(x, CH); cx.stroke(); });
  cx.setLineDash([]);
  // vùng cảnh báo / điểm mù: 2 cánh theo hình mẫu (TRƯỚC / SAU / ghép)
  const d = c.dirs, W = c.wings;
  ["left", "right"].forEach(side => {
    const st = wingStyle(), K = wingK() * (st === "both" ? 0.45 : 1);
    W[side].forEach((poly, k) => {
      if (st === "full" || st === "both") {
        cx.fillStyle = zoneColor(d[side].level, pulse, K);
        polyPath(cx, poly); cx.fill();
        if (k === 1) { cx.fillStyle = zoneColor(d[side].level, pulse, K); polyPath(cx, poly); cx.fill(); }   // lõi SAU đậm hơn
      }
      cx.strokeStyle = st === "line" ? zoneColor(d[side].level, 1, 3).replace(/[\d.]+\)$/, "0.9)") : "rgba(148,163,184,.8)";
      cx.lineWidth = st === "line" ? 2 : 1; cx.setLineDash([3, 3]); polyPath(cx, poly); cx.stroke(); cx.setLineDash([]);
    });
    if (st === "object" || st === "both") {              // vùng cam "chạy theo vật": sáng đúng chỗ vật trong góc mù
      c.objects.forEach(o => {
        if (!inPoly(o.x, o.y, W[side][0])) return;
        const [px, py] = P(o.x, o.y), col = o.level === "NGUY HIEM" ? "rgba(239,68,68," : "rgba(245,158,11,";
        glow(px, py, 2.6 * PX, col + Math.min(0.9, (o.level === "AN TOAN" ? 0.35 : 0.65) * wingK()) + ")");
      });
    }
  });
  cx.fillStyle = zoneColor(d.front.level, pulse);
  polyPath(cx, [[-1.8, 2.4], [1.8, 2.4], [4.2, 29], [-4.2, 29]]); cx.fill();
  cx.fillStyle = zoneColor(d.rear.level, pulse);
  polyPath(cx, [[-1.8, -2.4], [1.8, -2.4], [4.2, -23], [-4.2, -23]]); cx.fill();
  // viền hướng đang chọn
  cx.strokeStyle = "rgba(56,189,248,.8)"; cx.lineWidth = 1.5; cx.setLineDash([5, 4]);
  const sel = {front: [[-1.8, 2.4], [1.8, 2.4], [4.2, 29], [-4.2, 29]], rear: [[-1.8, -2.4], [1.8, -2.4], [4.2, -23], [-4.2, -23]],
    left: W.left[0], right: W.right[0]}[ego.active_dir];
  polyPath(cx, sel); cx.stroke(); cx.setLineDash([]);
  cx.fillStyle = "#94a3b8"; cx.font = "10px Segoe UI"; cx.textAlign = "center";
  cx.fillText({front: "Cánh: TRƯỚC", rear: "Cánh: SAU", merged: "Cánh: TRƯỚC+SAU"}[W.variant], CW / 2, CH - 8);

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
