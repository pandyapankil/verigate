import os
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from verigate.ai_parser import is_gemini_configured
from verigate.db import db_path_override, init_db, reset_db
from verigate.fixtures import PRESET_TICKETS
from verigate.gateway import (
    approve_intent,
    dispatch_intent,
    get_state_snapshot,
    naive_refund,
    propose_refund,
    reconcile_intent,
    run_benchmark,
)
from verigate.schemas import (
    ActionResponseOut,
    ApproveRequest,
    BenchmarkReportOut,
    DispatchRequest,
    DispatchResultOut,
    NaiveRefundRequest,
    ProposeRequest,
    ProposeResponseOut,
    StateSnapshotOut,
)


STATIC_DIR = Path(__file__).resolve().parents[1] / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db(seed=True)
    yield


app = FastAPI(title="VeriGate", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR, check_dir=False), name="static")


@app.get("/", response_class=FileResponse)
def index() -> FileResponse:
    index_path = STATIC_DIR / "index.html"
    if not index_path.is_file():
        raise HTTPException(status_code=404, detail="Frontend unavailable")
    return FileResponse(index_path, media_type="text/html")


@app.get("/api/health")
def health() -> dict[str, str | bool]:
    return {
        "status": "ok",
        "gemini_configured": is_gemini_configured(),
        "gemini_model": os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
        or "gemini-3.5-flash-lite",
    }


@app.get("/api/presets")
def presets() -> list[dict]:
    return PRESET_TICKETS


@app.post("/api/reset")
def reset() -> StateSnapshotOut:
    reset_db()
    return get_state_snapshot()


@app.post("/api/benchmark", response_model=BenchmarkReportOut)
def benchmark() -> BenchmarkReportOut:
    with TemporaryDirectory(prefix="verigate-benchmark-") as directory:
        token = db_path_override.set(str(Path(directory) / "benchmark.db"))
        try:
            init_db()
            return run_benchmark()
        finally:
            db_path_override.reset(token)


app.get("/api/state")(get_state_snapshot)
app.post("/api/refunds/propose", response_model=ProposeResponseOut)(propose_refund)
app.post("/api/refunds/{intent_id}/approve", response_model=ActionResponseOut)(approve_intent)
app.post("/api/refunds/{intent_id}/dispatch", response_model=ActionResponseOut)(dispatch_intent)
app.post("/api/refunds/{intent_id}/reconcile", response_model=ActionResponseOut)(reconcile_intent)
app.post("/api/naive/refund", response_model=DispatchResultOut)(naive_refund)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))
