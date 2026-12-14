import os
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import dsp
from .db import Base, SessionLocal, engine
from .models import Run


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)
    yield


app = FastAPI(title="BenchLog API", version="0.1.0", lifespan=lifespan)
_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
if _origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_origins,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["*"],
    )


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class RunIn(BaseModel):
    bits: int = Field(14, ge=8, le=18)
    fs_mhz: float = Field(100.0, gt=0)
    fin_mhz: float = Field(10.3, gt=0)
    amp_dbfs: float = Field(-1.0, ge=-120, le=0)
    noise_lsb: float = Field(0.7, ge=0)
    hd2_dbc: float = Field(-85.0, ge=-160, le=-20)
    hd3_dbc: float = Field(-80.0, ge=-160, le=-20)
    seed: int = Field(1, ge=0)  # numpy's default_rng rejects negative seeds
    min_enob: float = Field(11.5, ge=0, le=32)

    @model_validator(mode="after")
    def fin_below_nyquist(self):
        if self.fin_mhz >= self.fs_mhz / 2:
            raise ValueError("fin_mhz must be below fs_mhz / 2")
        return self


class RunOut(RunIn):
    model_config = ConfigDict(from_attributes=True)
    id: int
    created_at: datetime
    snr_db: float
    sinad_db: float
    sfdr_dbc: float
    thd_db: float
    enob: float
    status: Literal["pass", "fail"]


def _params(obj) -> dsp.CaptureParams:
    return dsp.CaptureParams(
        bits=obj.bits, fs_mhz=obj.fs_mhz, fin_mhz=obj.fin_mhz,
        amp_dbfs=obj.amp_dbfs, noise_lsb=obj.noise_lsb,
        hd2_dbc=obj.hd2_dbc, hd3_dbc=obj.hd3_dbc, seed=obj.seed,
    )


def _get_run_or_404(db: Session, run_id: int) -> Run:
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(404, "Run not found")
    return run


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.post("/api/runs", response_model=RunOut, status_code=201)
def create_run(body: RunIn, db: Session = Depends(get_db)):
    try:
        params = _params(body)
    except ValueError as exc:  
        raise HTTPException(422, str(exc)) from exc
    codes, m = dsp.simulate(params)
    result = dsp.analyze(codes, m, body.bits)
    status = "pass" if result["enob"] >= body.min_enob else "fail"

    run = Run(**body.model_dump(), **result, status=status)
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


@app.get("/api/runs", response_model=list[RunOut])
def list_runs(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    stmt = select(Run).order_by(Run.id.desc()).limit(limit).offset(offset)
    return db.scalars(stmt).all()


@app.get("/api/runs/{run_id}", response_model=RunOut)
def get_run(run_id: int, db: Session = Depends(get_db)):
    return _get_run_or_404(db, run_id)


@app.get("/api/runs/{run_id}/spectrum")
def get_spectrum(run_id: int, db: Session = Depends(get_db)):
    run = _get_run_or_404(db, run_id)
    params = _params(run)
    codes, m = dsp.simulate(params)
    spec = dsp.spectrum_dbfs(codes, run.bits)
    return {
        "fs_mhz": run.fs_mhz,
        "bin": m,
        "fin_actual_mhz": dsp.actual_fin_mhz(m, run.fs_mhz),
        "dbfs": [round(float(x), 2) for x in spec],
    }


@app.delete("/api/runs/{run_id}", status_code=204)
def delete_run(run_id: int, db: Session = Depends(get_db)):
    run = _get_run_or_404(db, run_id)
    db.delete(run)
    db.commit()
