import csv
import io
import uuid
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import HTTPException, UploadFile

from backend.database.repository import save_screening
from backend.engines.base import EngineNotConfigured
from backend.engines.registry import ENGINE_REGISTRY
from backend.models.screening import ComponentRecord, ModuleAResult, ModuleBResult
from backend.validators.csv_validator import parse_and_validate_csv

Mode = Literal["single", "circuit", "lot"]


def _result_for_component(
    component: ComponentRecord,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    engine = ENGINE_REGISTRY[component.component_type]
    try:
        module_a, module_b = engine.run_screening(component)
        module_a_result = asdict(module_a)
        module_b_result = asdict(module_b)
    except EngineNotConfigured as error:
        module_a = ModuleAResult(
            status="Review",
            explanation=str(error),
            available=False,
        )
        module_b = ModuleBResult(
            status="Review",
            risk="Review",
            explanation=str(error),
            available=False,
        )
        module_a_result = asdict(module_a)
        module_b_result = asdict(module_b)

    module_a_result.update({
        "component_id": component.component_id,
        "component_type": component.component_type,
        "lot_batch": component.lot_id,
    })
    module_b_result.update({
        "component_id": component.component_id,
        "component_type": component.component_type,
        "lot_batch": component.lot_id,
    })

    module_a_status = str(module_a_result.get("status", "")).lower()
    module_b_risk = str(module_b_result.get("risk", "")).lower()
    unavailable = not module_a_result.get("available", True) or not module_b_result.get("available", True)
    if module_a_status == "anomaly" or module_b_risk in {"high", "critical"}:
        status = "REJECTED / FAIL"
        reason = "At least one configured analysis engine flagged this component."
    elif (
        unavailable
        or module_a_status in {"review", "unavailable", "pending"}
        or module_b_risk == "review"
        or str(module_b_result.get("status", "")).lower() in {"review", "unavailable", "pending"}
    ):
        status = "REVIEW / AT-RISK"
        reason = "One or more component-specific analysis engines are unavailable or require review."
    else:
        status = "ACCEPTED / PASS"
        reason = "Both configured component-specific analysis engines completed without a review or failure flag."

    result = {
        "component_id": component.component_id,
        "component_type": component.component_type,
        "lot_id": component.lot_id,
        "module_a": module_a_result,
        "module_b": module_b_result,
        "status": status,
        "final_status": status,
        "reason": reason,
        "explanation": reason,
        "module_a_explanation": module_a_result["explanation"],
        "module_b_explanation": module_b_result["explanation"],
    }
    return result, module_a_result, module_b_result


def parse_uploaded_csv(contents: bytes, mode: Mode) -> list[ComponentRecord]:
    try:
        text = contents.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text, newline=""))
        if not reader.fieldnames:
            raise ValueError("CSV must include a header row.")
        headers = [header.strip() if header else "" for header in reader.fieldnames]
        reader.fieldnames = headers
        type_header = next(
            (header for header in headers if header.lower() in {"component_type", "type", "component"}),
            None,
        )
        id_header = next(
            (header for header in headers if header.lower() in {"component_id", "part_id", "id"}),
            None,
        )
        data_rows = [
            row for row in reader
            if any((value or "").strip() for value in row.values() if value is not None)
        ]
    except (UnicodeDecodeError, csv.Error) as error:
        raise ValueError(f"Invalid CSV: {error}") from error
    inferred_mode: Mode = "circuit" if mode == "circuit" or len(data_rows) > 1 else "single"
    component_type = None
    component_id = None
    if inferred_mode == "single" and data_rows:
        component_type = data_rows[0].get(type_header) if type_header else None
        component_id = data_rows[0].get(id_header) if id_header else None
    return parse_and_validate_csv(
        contents,
        mode=inferred_mode,
        component_type=component_type,
        component_id=component_id,
        circuit_id="provided" if inferred_mode == "circuit" else None,
    )


async def analyze_screening(
    *,
    file: UploadFile,
    csv_bytes: bytes,
    mode: Mode,
    component_type: str | None,
    component_id: str | None,
    circuit_id: str | None,
    lot_id: str,
    screening_id: str | None,
    user_email: str,
) -> dict[str, Any]:
    try:
        components = parse_and_validate_csv(
            csv_bytes,
            mode=mode,
            component_type=component_type,
            component_id=component_id,
            circuit_id=circuit_id,
            lot_id=lot_id,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    rows: list[dict[str, Any]] = []
    module_a_results: list[dict[str, Any]] = []
    module_b_results: list[dict[str, Any]] = []
    for component in components:
        result, module_a, module_b = _result_for_component(component)
        rows.append(result)
        module_a_results.append(module_a)
        module_b_results.append(module_b)

    accepted = sum(item["status"] == "ACCEPTED / PASS" for item in rows)
    review = sum(item["status"] == "REVIEW / AT-RISK" for item in rows)
    rejected = sum(item["status"] == "REJECTED / FAIL" for item in rows)
    actual_screening_id = screening_id or f"SCR-{uuid.uuid4().hex[:12].upper()}"
    lot_ids = sorted({component.lot_id for component in components if component.lot_id})
    overall_health = (
        "UNHEALTHY" if rejected
        else "REVIEW" if review
        else "HEALTHY"
    )
    response: dict[str, Any] = {
        "success": True,
        "screening_id": actual_screening_id,
        "user_email": user_email or "anonymous",
        "filename": file.filename or "screening.csv",
        "mode": mode,
        "circuit_id": circuit_id,
        "lot_id": (lot_ids[0] if mode == "lot" and len(lot_ids) == 1 else "") or (lot_id if not lot_ids else ""),
        "total_components": len(rows),
        "accepted": accepted,
        "review": review,
        "rejected": rejected,
        "pass_count": accepted,
        "monitor_count": review,
        "reject_count": rejected,
        "overall_health": overall_health,
        "results": rows,
        "module_a": module_a_results,
        "module_b": module_b_results,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    if mode == "lot":
        response["lot_ids"] = lot_ids
        response["lot_summary"] = {
            "lot_id": response["lot_id"],
            "lot_ids": lot_ids,
            "lot_count": len(lot_ids),
            "total_items": len(rows),
            "accepted": accepted,
            "review": review,
            "rejected": rejected,
            "overall_health": overall_health,
            "aggregation": "Independent component results; Lot_ID is identifier metadata only, with no lot-relative comparisons.",
        }
    save_screening(response)
    return response


def analyze_module(contents: bytes, module: Literal["module_a", "module_b"]) -> dict[str, Any]:
    try:
        components = parse_uploaded_csv(contents, "circuit")
    except ValueError as error:
        raise ValueError(str(error)) from error

    results: list[dict[str, Any]] = []
    for component in components:
        engine = ENGINE_REGISTRY[component.component_type]
        try:
            module_a, module_b = engine.run_screening(component)
            output = module_a if module == "module_a" else module_b
        except EngineNotConfigured as error:
            if module == "module_a":
                output = ModuleAResult(status="Review", explanation=str(error), available=False)
            else:
                output = ModuleBResult(
                    status="Review",
                    risk="Review",
                    explanation=str(error),
                    available=False,
                )
        result = asdict(output)
        result.update({
            "component_id": component.component_id,
            "component_type": component.component_type,
            "lot_batch": component.lot_id,
        })
        if module == "module_b":
            result["predicted_168h"] = output.predicted_168h
        results.append(result)

    if module == "module_a":
        anomaly_count = sum(result["status"].lower() == "anomaly" for result in results)
        normal_count = sum(result["status"].lower() in {"normal", "pass"} for result in results)
        return {
            "success": True,
            "total_components": len(results),
            "normal_components": normal_count,
            "anomaly_components": anomaly_count,
            "review_components": len(results) - normal_count - anomaly_count,
            "results": results,
        }

    high_count = sum(result.get("risk", "").lower() in {"high", "critical"} for result in results)
    review_count = sum(result.get("risk", "").lower() == "review" for result in results)
    normal_count = len(results) - high_count - review_count
    prediction_count = sum(
        result.get("available", True) and result.get("predicted_168h") is not None
        for result in results
    )
    return {
        "success": True,
        "total_components": len(results),
        "prediction_count": prediction_count,
        "normal_count": normal_count,
        "high_risk_count": high_count,
        "review_count": review_count,
        "results": results,
    }
