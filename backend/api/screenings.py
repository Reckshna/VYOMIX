from typing import Any

from fastapi import APIRouter, Body, File, Form, HTTPException, UploadFile

from backend.database.repository import (
    get_screening,
    list_analysis_runs,
    list_history_records,
    save_analysis_run,
    save_screening,
    screening_summary,
)
from backend.schemas.screening import ScreeningSave
from backend.services.screening_service import analyze_screening, parse_uploaded_csv
from backend.validators.csv_validator import parse_and_validate_csv

router = APIRouter(tags=["screenings"])


async def _read_csv(file: UploadFile) -> bytes:
    contents = await file.read(10 * 1024 * 1024 + 1)
    if len(contents) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="CSV file exceeds the 10 MiB upload limit.")
    return contents


@router.post("/screening/single")
async def screen_single(
    file: UploadFile = File(...),
    component_type: str = Form(...),
    component_id: str = Form(...),
    lot_id: str = Form(""),
    screening_id: str | None = Form(None),
    user_email: str = Form("anonymous"),
) -> dict[str, Any]:
    return await analyze_screening(
        file=file,
        csv_bytes=await _read_csv(file),
        mode="single",
        component_type=component_type,
        component_id=component_id,
        circuit_id=None,
        lot_id=lot_id,
        screening_id=screening_id,
        user_email=user_email,
    )


@router.post("/screening/circuit")
async def screen_circuit(
    file: UploadFile = File(...),
    circuit_id: str = Form(...),
    lot_id: str = Form(""),
    screening_id: str | None = Form(None),
    user_email: str = Form("anonymous"),
) -> dict[str, Any]:
    return await analyze_screening(
        file=file,
        csv_bytes=await _read_csv(file),
        mode="circuit",
        component_type=None,
        component_id=None,
        circuit_id=circuit_id,
        lot_id=lot_id,
        screening_id=screening_id,
        user_email=user_email,
    )


@router.post("/screening/lot")
async def screen_lot(
    file: UploadFile = File(...),
    component_type: str = Form(...),
    lot_id: str = Form(""),
    screening_id: str | None = Form(None),
    user_email: str = Form("anonymous"),
) -> dict[str, Any]:
    return await analyze_screening(
        file=file,
        csv_bytes=await _read_csv(file),
        mode="lot",
        component_type=component_type,
        component_id=None,
        circuit_id=None,
        lot_id=lot_id,
        screening_id=screening_id,
        user_email=user_email,
    )


@router.post("/screening/analyze")
async def analyze_frontend_upload(
    file: UploadFile = File(...),
    screening_id: str | None = Form(None),
    circuit_id: str = Form(""),
    lot_id: str = Form(""),
    component_type: str = Form(""),
    screening_mode: str = Form(""),
    screening_type: str = Form("Burn-In"),
    user_email: str = Form("anonymous"),
) -> dict[str, Any]:
    del screening_type
    csv_bytes = await _read_csv(file)
    if screening_mode == "lot":
        try:
            parsed = parse_and_validate_csv(
                csv_bytes,
                mode="lot",
                component_type=component_type,
                lot_id=lot_id,
            )
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return await analyze_screening(
            file=file,
            csv_bytes=csv_bytes,
            mode="lot",
            component_type=parsed[0].component_type,
            component_id=None,
            circuit_id=None,
            lot_id=lot_id,
            screening_id=screening_id,
            user_email=user_email,
        )

    try:
        parsed = parse_uploaded_csv(csv_bytes, mode="single")
    except ValueError as error:
        if circuit_id.strip():
            raise HTTPException(status_code=400, detail=str(error)) from error
        try:
            parsed = parse_uploaded_csv(csv_bytes, mode="circuit")
        except ValueError as circuit_error:
            raise HTTPException(status_code=400, detail=str(circuit_error)) from circuit_error
    inferred_mode = "circuit" if circuit_id.strip() or len(parsed) > 1 else "single"
    return await analyze_screening(
        file=file,
        csv_bytes=csv_bytes,
        mode=inferred_mode,
        component_type=parsed[0].component_type if inferred_mode == "single" else None,
        component_id=parsed[0].component_id if inferred_mode == "single" else None,
        circuit_id=circuit_id or None,
        lot_id=lot_id,
        screening_id=screening_id,
        user_email=user_email,
    )


@router.get("/screenings/summary")
def get_screenings_summary(user_email: str = "anonymous") -> dict[str, Any]:
    return screening_summary(user_email)


@router.get("/screenings")
def get_screenings(user_email: str = "anonymous") -> dict[str, Any]:
    return {"success": True, "screenings": list_history_records(user_email)}


@router.get("/analysis-runs")
def get_analysis_runs(user_email: str = "anonymous") -> dict[str, Any]:
    return {"success": True, "analysis_runs": list_analysis_runs(user_email)}


@router.get("/screenings/{screening_id}")
def get_screening_by_id(screening_id: str) -> dict[str, Any]:
    screening = get_screening(screening_id)
    if screening is None:
        raise HTTPException(status_code=404, detail="Screening was not found.")
    return {"success": True, "screening": screening}


@router.post("/screenings")
def save_frontend_screening(payload: ScreeningSave) -> dict[str, Any]:
    return save_screening(payload.model_dump())


@router.post("/analysis-runs")
def save_frontend_analysis_run(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        return save_analysis_run(payload)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
