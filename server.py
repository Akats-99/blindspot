"""Máy chủ FastAPI cho giao diện "Blind-Spot Cockpit" (các route). Logic: session.py, schemas.py, blindspot/.

Chạy:  python server.py          (mở http://127.0.0.1:8000)
Toàn bộ logic (YOLO, DQN, RSU, rủi ro lai) là Python; thư mục web/ chỉ chứa giao diện HTML/JS.
"""
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from schemas import ControlReq, ResetReq, StepReq
from session import Session

ROOT = Path(__file__).resolve().parent


session = Session()
app = FastAPI(title="Blind-Spot Cockpit")


@app.post("/api/reset")
def api_reset(req: ResetReq):
    session.reset(req)
    return session.snapshot()


@app.post("/api/step")
def api_step(req: StepReq):
    session.step(req.n)
    return session.snapshot()


@app.get("/api/state")
def api_state():
    return session.snapshot()


@app.post("/api/control")
def api_control(req: ControlReq):
    session.control(req)
    return session.snapshot()


@app.post("/api/detect")
async def api_detect(request: Request, direction: str = "front", track: int = 1, imgsz: int = 320,
                     conf: float = 0.25, model: str = "", ts: float | None = None):
    data = await request.body()
    return await run_in_threadpool(session.detect, data, direction, bool(track), imgsz, conf, model, ts)


@app.get("/")
def index():
    return FileResponse(ROOT / "web" / "index.html")


app.mount("/static", StaticFiles(directory=ROOT / "web"), name="static")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)
