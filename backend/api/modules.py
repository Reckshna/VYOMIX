from typing import Any

from fastapi import APIRouter, File, HTTPException, UploadFile

from backend.api.screenings import _read_csv
from backend.services.screening_service import analyze_module

router = APIRouter(tags=["modules"])


async def _run_module(file: UploadFile, module: str) -> dict[str, Any]:
    try:
        return analyze_module(await _read_csv(file), module)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post("/module-a")
async def analyze_module_a(file: UploadFile = File(...)) -> dict[str, Any]:
    return await _run_module(file, "module_a")


@router.post("/module-a/analyze")
async def analyze_module_a_compat(file: UploadFile = File(...)) -> dict[str, Any]:
    return await _run_module(file, "module_a")


@router.post("/module-b/analyze")
async def analyze_module_b(file: UploadFile = File(...)) -> dict[str, Any]:
    return await _run_module(file, "module_b")
