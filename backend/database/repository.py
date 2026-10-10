import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DATABASE_PATH = Path(os.environ.get(
    "VYOMIX_SCREENINGS_DATABASE",
    Path(__file__).resolve().parents[1] / "data" / "screenings.sqlite3",
))


def _connect() -> sqlite3.Connection:
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    return connection


def initialize_database() -> None:
    with _connect() as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS screenings (
                screening_id TEXT PRIMARY KEY,
                user_email TEXT NOT NULL,
                created_at TEXT NOT NULL,
                payload_json TEXT NOT NULL
            )
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_screenings_user_created
            ON screenings(user_email, created_at DESC)
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS analysis_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_email TEXT NOT NULL,
                created_at TEXT NOT NULL,
                payload_json TEXT NOT NULL
            )
        """)


def _history_record(payload: dict[str, Any], created_at: str | None = None) -> dict[str, Any]:
    results = payload.get("results") or []
    pass_count = int(payload.get("pass_count", payload.get("accepted", 0)) or 0)
    review_count = int(payload.get("monitor_count", payload.get("review", 0)) or 0)
    reject_count = int(payload.get("reject_count", payload.get("rejected", 0)) or 0)
    module_a = payload.get("module_a") or []
    module_b = payload.get("module_b") or []
    anomaly_count = int(payload.get("module_a_anomaly_count") or sum(
        item.get("status") == "Anomaly" for item in module_a
    ))
    at_risk_count = int(payload.get("module_b_at_risk_count") or sum(
        item.get("risk") in {"High", "Review"} for item in module_b
    ))
    total = int(payload.get("total_components", len(results)) or 0)
    timestamp = created_at or payload.get("created_at") or datetime.now(timezone.utc).isoformat()
    overall = payload.get("overall_health")
    if not overall:
        overall = "REJECTED / FAIL" if reject_count else "REVIEW / AT-RISK" if review_count else "ACCEPTED / PASS"
    return {
        **payload,
        "screening_id": payload.get("screening_id"),
        "screeningId": payload.get("screening_id"),
        "user_email": payload.get("user_email", "anonymous"),
        "filename": payload.get("filename", ""),
        "component": payload.get("circuit_id") or (results[0].get("component_id") if results else ""),
        "components": total,
        "total_components": total,
        "passCount": pass_count,
        "reviewCount": review_count,
        "rejectCount": reject_count,
        "moduleAAnomalies": anomaly_count,
        "moduleBAtRisk": at_risk_count,
        "moduleA": module_a,
        "moduleB": module_b,
        "results": results,
        "status": overall,
        "date": timestamp[:10],
        "created_at": timestamp,
    }


def save_screening(payload: dict[str, Any]) -> dict[str, Any]:
    screening_id = str(payload.get("screening_id") or "").strip()
    if not screening_id:
        raise ValueError("screening_id is required.")
    created_at = str(payload.get("created_at") or datetime.now(timezone.utc).isoformat())
    email = str(payload.get("user_email") or "anonymous")
    normalized = _history_record(payload, created_at)
    normalized["screening_id"] = screening_id
    normalized["screeningId"] = screening_id
    with _connect() as connection:
        connection.execute(
            """
            INSERT INTO screenings(screening_id, user_email, created_at, payload_json)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(screening_id) DO UPDATE SET
                user_email = excluded.user_email,
                created_at = excluded.created_at,
                payload_json = excluded.payload_json
            """,
            (screening_id, email, created_at, json.dumps(normalized, allow_nan=False)),
        )
    return {"success": True, "screening_id": screening_id, "created_at": created_at}


def list_screenings(user_email: str) -> list[dict[str, Any]]:
    with _connect() as connection:
        rows = connection.execute(
            "SELECT payload_json FROM screenings WHERE user_email = ? ORDER BY created_at DESC",
            (user_email or "anonymous",),
        ).fetchall()
    return [json.loads(row["payload_json"]) for row in rows]


def _analysis_run_history_record(
    payload: dict[str, Any],
    run_id: int,
    created_at: str,
) -> dict[str, Any]:
    module = str(payload.get("module") or "").strip().lower()
    results = payload.get("results") or []
    module_a = results if module == "module a" else []
    module_b = results if module == "module b" else []
    anomaly_count = sum(item.get("status") == "Anomaly" for item in module_a)
    at_risk_count = sum(item.get("risk") in {"High", "Review"} for item in module_b)
    normal_count = (
        sum(item.get("status") in {"Normal", "Pass"} for item in module_a)
        if module == "module a"
        else sum(item.get("risk") in {"Normal", "Accepted", "Low"} for item in module_b)
    )
    review_count = (
        sum(item.get("status") == "Review" for item in module_a)
        if module == "module a"
        else sum(item.get("risk") == "Review" for item in module_b)
    )
    failed_count = anomaly_count if module == "module a" else sum(
        item.get("risk") == "High" for item in module_b
    )
    normalized_results = []
    for item in results:
        if module == "module a":
            result_status = (
                "MODULE A: ANOMALY"
                if item.get("status") == "Anomaly"
                else "MODULE A: REVIEW"
                if item.get("status") == "Review"
                else "MODULE A: NORMAL"
            )
            module_a_result = item
            module_b_result = {}
        else:
            result_status = (
                "MODULE B: HIGH RISK"
                if item.get("risk") == "High"
                else "MODULE B: REVIEW"
                if item.get("risk") == "Review"
                else "MODULE B: COMPLETE"
            )
            module_a_result = {}
            module_b_result = item
        normalized_results.append({
            "component_id": item.get("component_id"),
            "module_a": module_a_result,
            "module_b": module_b_result,
            "status": result_status,
            "reason": item.get("explanation") or item.get("error") or "",
            "explanation": item.get("explanation") or item.get("error") or "",
        })

    screening_id = str(payload.get("screening_id") or f"ANALYSIS-{run_id}")
    module_label = "Module A" if module == "module a" else "Module B"
    return {
        **payload,
        "analysis_run_id": run_id,
        "analysis_module": module_label,
        "screening_id": screening_id,
        "screeningId": screening_id,
        "user_email": payload.get("user_email", "anonymous"),
        "filename": payload.get("filename", ""),
        "component": results[0].get("component_id") if results else "",
        "components": len(results),
        "total_components": len(results),
        "passCount": normal_count,
        "reviewCount": review_count,
        "rejectCount": failed_count,
        "moduleAAnomalies": anomaly_count,
        "moduleBAtRisk": at_risk_count,
        "moduleA": module_a,
        "moduleB": module_b,
        "results": normalized_results,
        "status": f"{module_label.upper()} ANALYSIS",
        "date": created_at[:10],
        "created_at": created_at,
    }


def list_analysis_runs(user_email: str) -> list[dict[str, Any]]:
    screenings = list_screenings(user_email)
    completed_screening_ids = {
        str(item.get("screening_id"))
        for item in screenings
        if item.get("screening_id")
    }
    with _connect() as connection:
        rows = connection.execute(
            """
            SELECT id, created_at, payload_json FROM analysis_runs
            WHERE user_email = ? ORDER BY created_at DESC, id DESC
            """,
            (user_email or "anonymous",),
        ).fetchall()

    latest_by_module: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        payload = json.loads(row["payload_json"])
        screening_id = str(payload.get("screening_id") or "")
        if screening_id in completed_screening_ids:
            continue
        module = str(payload.get("module") or "").strip().lower()
        if module not in {"module a", "module b"} or not isinstance(payload.get("results"), list):
            continue
        key = (screening_id or f"analysis-{row['id']}", module)
        latest_by_module.setdefault(
            key,
            _analysis_run_history_record(payload, row["id"], row["created_at"]),
        )
    return list(latest_by_module.values())


def list_history_records(user_email: str) -> list[dict[str, Any]]:
    records = list_screenings(user_email) + list_analysis_runs(user_email)
    return sorted(records, key=lambda item: str(item.get("created_at") or ""), reverse=True)


def get_screening(screening_id: str) -> dict[str, Any] | None:
    with _connect() as connection:
        row = connection.execute(
            "SELECT payload_json FROM screenings WHERE screening_id = ?",
            (screening_id,),
        ).fetchone()
    return json.loads(row["payload_json"]) if row else None


def screening_summary(user_email: str) -> dict[str, Any]:
    screenings = list_history_records(user_email)
    component_results = [
        (item, result)
        for item in screenings
        for result in item.get("results", [])
    ]
    results = [result for _, result in component_results]
    pass_count = sum(int(item.get("passCount", 0) or 0) for item in screenings)
    review_count = sum(int(item.get("reviewCount", 0) or 0) for item in screenings)
    failed_count = sum(int(item.get("rejectCount", 0) or 0) for item in screenings)
    anomaly_count = sum((result.get("module_a") or {}).get("status") == "Anomaly" for result in results)
    at_risk_count = sum((result.get("module_b") or {}).get("risk") in {"High", "Review"} for result in results)
    latest = screenings[0] if screenings else None
    component_lists: dict[str, list[dict[str, Any]]] = {
        "total": [],
        "accepted": [],
        "module_a_anomalies": [],
        "module_b_at_risk": [],
        "review": [],
        "rejected": [],
    }
    for screening, result in component_results:
        module_a = result.get("module_a") or {}
        module_b = result.get("module_b") or {}
        measurements = module_b.get("measurements") or {}
        predictions = module_b.get("predictions") or {}
        module_b_prediction = module_b.get("predicted_168h")
        if module_b_prediction is None:
            module_b_prediction = measurements.get("predicted_168h")
        if module_b_prediction is None:
            module_b_prediction = predictions.get("Primary_Value_168h")
        if module_b_prediction is None:
            module_b_prediction = predictions.get("RDSon_mOhm_168h")
        component = {
            "screening_id": screening.get("screening_id"),
            "component_id": result.get("component_id"),
            "lot_batch": result.get("lot_id") or module_a.get("lot_batch") or module_b.get("lot_batch"),
            "status": result.get("status"),
            "module_b_risk": module_b.get("risk"),
            "module_a_score": module_a.get("score", module_a.get("anomaly_score")),
            "module_b_prediction": module_b_prediction,
            "module_b_drift": measurements.get("drift"),
            "reason": result.get("reason") or result.get("explanation"),
        }
        component_lists["total"].append(component)
        status = result.get("status")
        standalone_module = screening.get("analysis_module")
        module_a_standalone = standalone_module == "Module A"
        module_b_standalone = standalone_module == "Module B"
        is_accepted = status == "ACCEPTED / PASS" or (
            module_a_standalone and module_a.get("status") in {"Normal", "Pass"}
        ) or (
            module_b_standalone and module_b.get("risk") in {"Normal", "Accepted", "Low"}
        )
        is_review = status == "REVIEW / AT-RISK" or (
            module_a_standalone and module_a.get("status") == "Review"
        ) or (
            module_b_standalone and module_b.get("risk") == "Review"
        )
        is_rejected = status == "REJECTED / FAIL" or (
            module_a_standalone and module_a.get("status") == "Anomaly"
        ) or (
            module_b_standalone and module_b.get("risk") == "High"
        )
        if is_accepted:
            component_lists["accepted"].append(component)
        if module_a.get("status") == "Anomaly":
            component_lists["module_a_anomalies"].append(component)
        if module_b.get("risk") in {"High", "Review"}:
            component_lists["module_b_at_risk"].append(component)
        if is_review:
            component_lists["review"].append(component)
        if is_rejected:
            component_lists["rejected"].append(component)
    return {
        "success": True,
        "total_components": len(results),
        "pass_count": pass_count,
        "module_a_anomaly_count": anomaly_count,
        "module_b_at_risk_count": at_risk_count,
        "review_count": review_count,
        "failed_count": failed_count,
        "component_lists": component_lists,
        "latest_screening": latest,
    }


def save_analysis_run(payload: dict[str, Any]) -> dict[str, Any]:
    module = str(payload.get("module") or "").strip()
    if module not in {"Module A", "Module B"}:
        raise ValueError("module must be 'Module A' or 'Module B'.")
    if not str(payload.get("screening_id") or "").strip():
        raise ValueError("screening_id is required.")
    if not isinstance(payload.get("results"), list):
        raise ValueError("results must be a list.")

    created_at = datetime.now(timezone.utc).isoformat()
    with _connect() as connection:
        email = str(payload.get("user_email") or "anonymous")
        rows = connection.execute(
            "SELECT id, payload_json FROM analysis_runs WHERE user_email = ? ORDER BY id DESC",
            (email,),
        ).fetchall()
        existing_id = next(
            (
                row["id"]
                for row in rows
                if json.loads(row["payload_json"]).get("screening_id") == payload["screening_id"]
                and json.loads(row["payload_json"]).get("module") == module
            ),
            None,
        )
        serialized = json.dumps(payload, allow_nan=False)
        if existing_id is None:
            cursor = connection.execute(
                "INSERT INTO analysis_runs(user_email, created_at, payload_json) VALUES (?, ?, ?)",
                (email, created_at, serialized),
            )
            run_id = cursor.lastrowid
        else:
            connection.execute(
                "UPDATE analysis_runs SET created_at = ?, payload_json = ? WHERE id = ?",
                (created_at, serialized, existing_id),
            )
            run_id = existing_id
    return {"success": True, "analysis_run_id": run_id, "created_at": created_at}
