"use strict";
/* Khởi động */
/* ---------------------------------------------------------------- khởi động */
(async function init() {
  camShow("none");
  try { S = await api("/api/state"); fillFollow(); $("algo").value = S.requested_algo; $("nveh").value = S.params.n_vehicles;
    $("speed").value = S.params.speed_kmh; $("rsu").value = S.params.rsu_spacing; render(); }
  catch (e) { $("notice").hidden = false; $("notice").textContent = "Không kết nối được máy chủ Python: " + e.message; }
  (function loop() { if (S && !auto) drawCockpit(); requestAnimationFrame(loop); })();
})();
