"""Kiểu dữ liệu của các API."""
from pydantic import BaseModel


class ResetReq(BaseModel):
    algo: str = "dqn"
    n_vehicles: int = 25
    speed_kmh: float = 50.0
    rsu_spacing: float = 300.0
    follow: int = 0
    scenario: str = "normal"
    cloud: bool = True


class ControlReq(BaseModel):
    signal: int | None = None
    active_dir: str | None = None
    follow: int | None = None
    gear: str | None = None
    wing_mode: str | None = None
    stopped_pct: float | None = None
    n_moto: int | None = None
    n_bike: int | None = None
    n_ped: int | None = None


class StepReq(BaseModel):
    n: int = 1
