"""REST routes for parameter optimization."""

from fastapi import APIRouter, HTTPException
from web.services.optimize_service import OptimizeService

router = APIRouter(tags=["optimize"])
_optimize_svc = OptimizeService()


@router.post("/optimize/run")
async def run_optimize(stages: dict | None = None):
    stage_list = (stages or {}).get("stages", [1, 2, 3])
    run_id = _optimize_svc.start(stages=stage_list)
    return {"run_id": run_id}


@router.get("/optimize/status/{run_id}")
async def get_status(run_id: str):
    status = _optimize_svc.get_status(run_id)
    if status.get("status") == "not_found":
        raise HTTPException(status_code=404, detail="run_id not found")
    return status
