"use strict";
/* Camera thực tế / ảnh tĩnh gọi /api/detect */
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
  if (video.src) { video.pause(); video.removeAttribute("src"); video.load(); }      // đang phát file video
  if (camStream) camStream.getTracks().forEach(t => t.stop());
  camStream = null; video.srcObject = null; camInfo = null; octx.clearRect(0, 0, ov.width, ov.height);
  camShow(stillMode ? "still" : "none"); $("btnCam").textContent = "Bật Camera"; $("camInfo").textContent = "Camera đang tắt";
  renderCamPanel();
}
function sizeOverlay() { const b = $("camBox").getBoundingClientRect(); ov.width = b.width; ov.height = b.height; }
window.addEventListener("resize", () => { if (camRunning || stillMode) sizeOverlay(); });

async function sendFrame(srcEl, w, h, track) {
  const gw = Math.min(w, Math.max(480, +$("imgsz").value));      // gửi ảnh đủ lớn để vật nhỏ/xa còn thấy rõ
  grab.width = gw; grab.height = Math.round(gw * h / w);
  grab.getContext("2d").drawImage(srcEl, 0, 0, grab.width, grab.height);
  const blob = await new Promise(res => grab.toBlob(res, "image/jpeg", 0.88));
  const q = new URLSearchParams({direction: S.cockpit.ego.active_dir, track: track ? 1 : 0, imgsz: $("imgsz").value,
                                 conf: $("conf").value, model: $("model").value});
  if (frameMode()) q.set("ts", video.currentTime);               // tracker dùng đúng thời gian của video
  const r = await fetch("/api/detect?" + q, {method: "POST", body: blob});
  return r.json();
}
const VSTEP = 1 / 15;                    // chế độ từng khung: mỗi lần tiến 1/15 s của video
const frameMode = () => !!video.src && $("vmode").value === "frame";
const seekTo = t => new Promise(res => { video.onseeked = res; video.currentTime = t; });
async function camLoop() {
  if (!camRunning) return;
  if (frameMode()) {                      // xử lý lần lượt từng khung, không bỏ sót khung nào dù YOLO chậm
    if (!video.paused) video.pause();
    if (!camBusy && video.videoWidth) {
      camBusy = true;
      try {
        camInfo = await sendFrame(video, video.videoWidth, video.videoHeight, true); drawOverlay(); renderCamPanel();
        const nt = video.currentTime + VSTEP * +$("vrate").value;
        await seekTo(nt >= video.duration ? 0 : nt);
      } catch (e) { console.error(e); } finally { camBusy = false; }
    }
    camTimer = setTimeout(camLoop, 0);
    return;
  }
  if (video.src && video.paused) video.play();
  video.playbackRate = video.src ? +$("vrate").value : 1;
  if (!camBusy && video.videoWidth) {
    camBusy = true;
    try { camInfo = await sendFrame(video, video.videoWidth, video.videoHeight, true); drawOverlay(); renderCamPanel(); }
    catch (e) { console.error(e); } finally { camBusy = false; }
  }
  camTimer = setTimeout(camLoop, 60);
}
$("fileVid").onchange = async e => {
  const f = e.target.files[0]; if (!f) return;
  if (camRunning) stopCam();
  stillMode = false;
  video.srcObject = null; video.src = URL.createObjectURL(f); video.muted = true; video.loop = true; video.playsInline = true;
  e.target.value = "";
  try { await video.play(); } catch (err) { $("camInfo").textContent = "Không phát được video: " + err.message; return; }
  camRunning = true; camShow("video"); $("btnCam").textContent = "Dừng video";
  if (!auto) setAuto(true);               // video chạy theo thời gian thực nên mô phỏng cũng phải chạy
  sizeOverlay(); camLoop();
};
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
// ---- chiếu 2 cánh góc mù lên hình camera (mô hình lỗ kim, KHỚP với cách ước lượng khoảng cách trong config.py) ----
const CAM = {focal: 0.9, height: 1.3, horizon: 0.5, near: 0.6};       // focal/W, độ cao camera (m), vị trí đường chân trời, cắt gần (m)
function egoToCam(dir, x, y) {                                         // ngược của cam_to_ego (world_base.py)
  return {front: [x, y], rear: [-x, -y], right: [-y, x], left: [y, -x]}[dir];   // [lat, fwd]
}
function clipNear(pts) {                                               // cắt đa giác (lat,fwd) bằng fwd >= near
  const out = [], n = CAM.near;
  for (let i = 0; i < pts.length; i++) {
    const a = pts[i], b = pts[(i + 1) % pts.length], ain = a[1] >= n, bin = b[1] >= n;
    if (ain) out.push(a);
    if (ain !== bin) { const t = (n - a[1]) / (b[1] - a[1]); out.push([a[0] + t * (b[0] - a[0]), n]); }
  }
  return out;
}
function drawWingsOnCam(dir) {
  const W = S.cockpit.wings, d = S.cockpit.dirs, aspect = ov.width / ov.height, st = wingStyle(), K = wingK();
  ["left", "right"].forEach(side => {
    W[side].forEach((poly, k) => {
      const pts = clipNear(poly.map(([x, y]) => egoToCam(dir, x, y)));
      if (pts.length < 3) return;
      const px = pts.map(([lat, fwd]) => [(0.5 + CAM.focal * lat / fwd) * ov.width, (CAM.horizon + CAM.focal * aspect * CAM.height / fwd) * ov.height]);
      const lvl = d[side].level, col = LV[lvl].c;
      octx.beginPath(); px.forEach(([X, Y], i) => i ? octx.lineTo(X, Y) : octx.moveTo(X, Y)); octx.closePath();
      if (st !== "line" && st !== "object") { octx.fillStyle = zoneColor(lvl, 0.5, K * (k === 1 ? 1.3 : 1) * (st === "both" ? 0.5 : 1) * 1.6); octx.fill(); }
      octx.strokeStyle = col; octx.lineWidth = 2; octx.setLineDash([6, 4]); octx.stroke(); octx.setLineDash([]);
      const vis = px.some(([X, Y]) => X > 0 && X < ov.width && Y > 0 && Y < ov.height);   // có phần nằm trong ảnh
      if (k === 0 && vis) {                                            // nhãn ở tâm phần nhìn thấy
        const mx = px.reduce((s, p) => s + p[0], 0) / px.length, my = px.reduce((s, p) => s + p[1], 0) / px.length;
        octx.font = "bold 12px Segoe UI"; octx.textAlign = "center"; octx.fillStyle = col;
        octx.fillText("GÓC MÙ " + DIRS[side], Math.max(50, Math.min(ov.width - 50, mx)), Math.max(14, Math.min(ov.height - 6, my)));
        octx.textAlign = "start";
      }
    });
  });
}
function drawOverlay() {
  octx.clearRect(0, 0, ov.width, ov.height);
  if (!camInfo || !camInfo.detections) return;
  if (S && S.cockpit) drawWingsOnCam(camInfo.direction || S.cockpit.ego.active_dir);
  camInfo.detections.forEach(d => {
    const [x1, y1, x2, y2] = d.bbox, X = x1 * ov.width, Y = y1 * ov.height, w = (x2 - x1) * ov.width, h = (y2 - y1) * ov.height, col = LV[d.level].c;
    octx.strokeStyle = col; octx.lineWidth = 3; octx.strokeRect(X, Y, w, h);
    if (d.wing) { octx.strokeStyle = "#fb923c"; octx.lineWidth = 2; octx.setLineDash([5, 3]); octx.strokeRect(X - 4, Y - 4, w + 8, h + 8); octx.setLineDash([]); }
    const t = `${d.label} ${(d.conf * 100).toFixed(0)}% • ${d.dist.toFixed(2)}m` + (d.wing ? ` • TRONG GÓC MÙ ${DIRS[d.wing]}` : "");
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
    const list = camInfo.detections.map(d => `<div class="row">• <b>${d.label}</b> (${(d.conf * 100).toFixed(0)}%)${d.wing ? ` <b class="lv-warn">[trong góc mù ${DIRS[d.wing]}]</b>` : ""} | ${d.pos} | ~${d.dist.toFixed(2)}m | TTC ${fmtTtc(d.ttc)} | Risk ${(d.risk * 100).toFixed(1)}%</div>`).join("") || `<div class="row dim">${camInfo.early_exit ? "S1: không có chuyển động trong phạm vi → thoát sớm, không chạy YOLO." : "Không phát hiện phương tiện/người."}</div>`;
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
      <div class="row">${r ? (r.early ? "S1: thoát sớm (không có vật trong phạm vi)" : `Xử lý tại: <b>${r.cloud ? "Cloud" : "S" + r.rsu}</b> (Hybrid (TTC + MLP))`) : "—"}</div>
      <div class="row">${st.top ? `TTC ${fmtTtc(st.top.ttc)} | AI Risk <b>${(st.top.risk * 100).toFixed(1)}%</b>` : "TTC ∞ | AI Risk 0%"}</div>
      <div class="row">${r ? `Pipeline AI (S2+S4): <b>${(r.pipeline_ms || 0).toFixed(0)} ms</b> | Tổng E2E: <b>${r.e2e.toFixed(3)} s</b>` : ""}</div>
      <hr><div class="row dim">Bật camera hoặc tải ảnh để thay dữ liệu mô phỏng bằng nhận diện YOLO thật.</div>`;
  }
}
