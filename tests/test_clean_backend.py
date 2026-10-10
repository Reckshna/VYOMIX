import asyncio
import csv
import io
import json

import pytest
from starlette.datastructures import UploadFile

from backend.api.main import app
from backend.api.screenings import (
    analyze_frontend_upload,
    get_screenings,
    get_screenings_summary,
    save_frontend_analysis_run,
)
from backend.database import repository
from backend.engines.registry import ENGINE_REGISTRY
from backend.engines import trained as trained_engine
from backend.services.screening_service import analyze_module, analyze_screening
from backend.services import trained_ml_client

MOSFET_COLUMNS = (
    "IGSS_uA_0h", "IGSS_uA_24h", "IDSS_uA_0h", "IDSS_uA_24h",
    "VGSth_V_0h", "VGSth_V_24h", "RDSon_mOhm_0h", "RDSon_mOhm_24h",
)
RESISTOR_COLUMNS = (
    "Resistance_Ohm_0h", "Resistance_Ohm_24h", "Voltage_V_0h", "Voltage_V_24h",
    "Current_A_0h", "Current_A_24h", "Power_W_0h", "Power_W_24h",
)
DIODE_COLUMNS = (
    "ForwardVoltage_V_0h", "ForwardVoltage_V_24h",
    "ForwardCurrent_mA_0h", "ForwardCurrent_mA_24h",
    "ReverseLeakage_uA_0h", "ReverseLeakage_uA_24h",
    "ReverseVoltage_V_0h", "ReverseVoltage_V_24h",
)
CAPACITOR_COLUMNS = (
    "Capacitance_uF_0h", "Capacitance_uF_24h", "ESR_Ohm_0h", "ESR_Ohm_24h",
    "LeakageCurrent_uA_0h", "LeakageCurrent_uA_24h", "Voltage_V_0h", "Voltage_V_24h",
)
SCHEMAS = {
    "mosfet": MOSFET_COLUMNS,
    "resistor": RESISTOR_COLUMNS,
    "diode": DIODE_COLUMNS,
    "capacitor": CAPACITOR_COLUMNS,
}
MEASUREMENT_COLUMNS = tuple(dict.fromkeys(column for columns in SCHEMAS.values() for column in columns))
PRIMARY_COLUMNS = {
    "mosfet": ("IDSS_uA_0h", "IDSS_uA_24h"),
    "resistor": ("Resistance_Ohm_0h", "Resistance_Ohm_24h"),
    "diode": ("ReverseLeakage_uA_0h", "ReverseLeakage_uA_24h"),
    "capacitor": ("ESR_Ohm_0h", "ESR_Ohm_24h"),
}


def make_csv(rows):
    headers = ["component_id", "component_type", "lot_id", *MEASUREMENT_COLUMNS]
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=headers)
    writer.writeheader()
    for component_id, component_type in rows:
        values = {
            "component_id": component_id,
            "component_type": component_type,
            "lot_id": "LOT-1",
        }
        values.update({column: "1.25" for column in SCHEMAS[component_type]})
        values.update({column: "1.25" for column in PRIMARY_COLUMNS[component_type]})
        writer.writerow(values)
    return stream.getvalue()


def install_fake_ml_service(monkeypatch):
        calls = []

        def fake_screen_component(**payload):
            calls.append(payload)
            value_0h = payload["value_0h"]
            return {
                "anomaly_score": 1.0,
                "anomaly_threshold": 9.3,
                "anomaly_detected": False,
                "value_0h": value_0h,
                "value_24h": payload["value_24h"],
                "predicted_168h": value_0h * 1.05,
                "drift": value_0h * 0.05,
                "drift_percentage": 5.0,
                "decision": "ACCEPTED",
            }

        monkeypatch.setattr(trained_engine, "screen_component", fake_screen_component)
        return calls


@pytest.mark.parametrize(
    ("drift_percentage", "expected_risk"),
    [(0.31, "Normal"), (10.0, "Review"), (20.0, "High")],
)
def test_module_b_risk_uses_its_forecast_when_module_a_flags_anomaly(
    monkeypatch, drift_percentage, expected_risk
):
    def fake_screen_component(**payload):
        value_0h = payload["value_0h"]
        drift = abs(value_0h) * drift_percentage / 100
        return {
            "anomaly_score": 12.0,
            "anomaly_threshold": 9.3,
            "anomaly_detected": True,
            "value_0h": value_0h,
            "value_24h": payload["value_24h"],
            "predicted_168h": value_0h + drift,
            "drift": drift,
            "drift_percentage": drift_percentage,
            "decision": "HIGH RISK",
        }

    monkeypatch.setattr(trained_engine, "screen_component", fake_screen_component)
    csv_bytes = make_csv([("R1", "resistor")]).encode()
    module_a = analyze_module(csv_bytes, "module_a")["results"][0]
    module_b = analyze_module(csv_bytes, "module_b")["results"][0]

    assert module_a["status"] == "Anomaly"
    assert module_b["risk"] == expected_risk


def initialize_test_database(monkeypatch, tmp_path):
    monkeypatch.setattr(repository, "DATABASE_PATH", tmp_path / "screenings.sqlite3")
    repository.initialize_database()


def test_api_exposes_screening_and_history_routes():
    paths = app.openapi()["paths"]
    assert "/screening/single" in paths
    assert "/screening/circuit" in paths
    assert "/screening/lot" in paths
    assert "/screenings" in paths
    assert "/analysis-runs" in paths
    assert "/screenings/{screening_id}" in paths


def test_standalone_module_runs_are_in_history_and_hidden_after_combined_screening(monkeypatch, tmp_path):
    initialize_test_database(monkeypatch, tmp_path)
    save_frontend_analysis_run({
        "screening_id": "SCR-MODULE-ONLY",
        "user_email": "test@example.com",
        "module": "Module A",
        "filename": "mosfet.csv",
        "results": [{
            "component_id": "Q1",
            "status": "Anomaly",
            "score": 12.5,
            "explanation": "Anomaly detected.",
        }],
    })

    standalone_history = get_screenings("test@example.com")["screenings"]
    assert len(standalone_history) == 1
    assert standalone_history[0]["analysis_module"] == "Module A"
    assert standalone_history[0]["moduleAAnomalies"] == 1
    summary = get_screenings_summary("test@example.com")
    assert summary["total_components"] == 1
    assert summary["module_a_anomaly_count"] == 1
    assert summary["failed_count"] == 1
    assert len(summary["component_lists"]["rejected"]) == 1
    assert summary["latest_screening"]["analysis_module"] == "Module A"

    repository.save_screening({
        "screening_id": "SCR-MODULE-ONLY",
        "user_email": "test@example.com",
        "filename": "mosfet.csv",
        "total_components": 1,
        "module_a": [{
            "component_id": "Q1",
            "status": "Anomaly",
            "score": 12.5,
        }],
        "module_b": [{
            "component_id": "Q1",
            "risk": "High",
            "predicted_168h": 5.0,
        }],
        "results": [{
            "component_id": "Q1",
            "module_a": {"status": "Anomaly", "score": 12.5},
            "module_b": {"risk": "High", "predicted_168h": 5.0},
            "status": "REJECTED / FAIL",
        }],
    })

    combined_history = repository.list_history_records("test@example.com")
    assert len(combined_history) == 1
    assert combined_history[0].get("analysis_module") is None
    assert combined_history[0]["moduleAAnomalies"] == 1
    assert combined_history[0]["moduleBAtRisk"] == 1


def test_standalone_module_b_run_is_visible_and_repeat_is_updated(monkeypatch, tmp_path):
    initialize_test_database(monkeypatch, tmp_path)
    payload = {
        "screening_id": "SCR-MODULE-B",
        "user_email": "test@example.com",
        "module": "Module B",
        "filename": "diode.csv",
        "results": [{
            "component_id": "D1", "risk": "Normal", "status": "Normal",
            "predicted_168h": 0.8, "measurements": {"drift": 0.01},
        }, {
            "component_id": "D2", "risk": "Review", "status": "Review",
            "predicted_168h": 0.9, "measurements": {"drift": 0.1},
        }, {
            "component_id": "D3", "risk": "High", "status": "High",
            "predicted_168h": 1.1, "measurements": {"drift": 0.3},
        }],
    }
    first = repository.save_analysis_run(payload)
    second = repository.save_analysis_run(payload)
    runs = repository.list_analysis_runs("test@example.com")

    assert first["analysis_run_id"] == second["analysis_run_id"]
    assert len(runs) == 1
    assert runs[0]["analysis_module"] == "Module B"
    assert runs[0]["moduleBAtRisk"] == 2
    assert runs[0]["passCount"] == 1
    assert runs[0]["reviewCount"] == 1
    assert runs[0]["rejectCount"] == 1
    assert runs[0]["results"][0]["module_b"]["predicted_168h"] == 0.8
    summary = repository.screening_summary("test@example.com")
    assert summary["total_components"] == 3
    assert summary["pass_count"] == 1
    assert summary["review_count"] == 1
    assert summary["failed_count"] == 1
    assert len(summary["component_lists"]["accepted"]) == 1
    assert len(summary["component_lists"]["review"]) == 1
    assert len(summary["component_lists"]["rejected"]) == 1


def test_component_types_use_independent_trained_engines():
    assert set(ENGINE_REGISTRY) == {"mosfet", "resistor", "diode", "capacitor"}
    assert len({type(engine) for engine in ENGINE_REGISTRY.values()}) == 4


def test_single_screening_returns_trained_results(monkeypatch, tmp_path):
    calls = install_fake_ml_service(monkeypatch)
    initialize_test_database(monkeypatch, tmp_path)
    csv_bytes = make_csv([("Q1", "mosfet")]).encode()
    upload = UploadFile(filename="mosfet.csv", file=io.BytesIO(csv_bytes))
    payload = asyncio.run(
        analyze_screening(
            file=upload,
            csv_bytes=csv_bytes,
            mode="single",
            component_type="mosfet",
            component_id="Q1",
            circuit_id=None,
            lot_id="",
            screening_id="SCR-TEST-1",
            user_email="test@example.com",
        )
    )
    assert payload["success"] is True
    assert payload["total_components"] == 1
    assert payload["overall_health"] == "HEALTHY"
    result = payload["results"][0]
    assert result["component_type"] == "mosfet"
    assert result["status"] == "ACCEPTED / PASS"
    assert result["module_a"]["score"] == 1.0
    assert result["module_a"]["available"] is True
    assert result["module_b"]["available"] is True
    assert result["module_b"]["risk"] == "Normal"
    assert result["module_b"]["predicted_168h"] is not None
    assert set(calls[0]) == {
        "component_type", "measurements", "value_0h", "value_24h",
    }
    assert calls[0]["measurements"]["VGS_th_V"] == 1.25


def test_circuit_screening_routes_each_component_and_persists_history(monkeypatch, tmp_path):
    calls = install_fake_ml_service(monkeypatch)
    initialize_test_database(monkeypatch, tmp_path)
    csv_bytes = make_csv([
        ("Q1", "mosfet"),
        ("R1", "resistor"),
        ("D1", "diode"),
        ("C1", "capacitor"),
    ]).encode()
    payload = asyncio.run(
        analyze_screening(
            file=UploadFile(filename="circuit.csv", file=io.BytesIO(csv_bytes)),
            csv_bytes=csv_bytes,
            mode="circuit",
            component_type=None,
            component_id=None,
            circuit_id="CIR-1",
            lot_id="",
            screening_id="SCR-TEST-2",
            user_email="test@example.com",
        )
    )
    history = repository.list_screenings("test@example.com")
    detail = repository.get_screening("SCR-TEST-2")
    summary = repository.screening_summary("test@example.com")
    assert [row["component_type"] for row in payload["results"]] == [
        "mosfet", "resistor", "diode", "capacitor",
    ]
    assert payload["overall_health"] == "HEALTHY"
    assert len(calls) == 4
    assert {call["component_type"] for call in calls} == {
        "MOSFET", "RESISTOR", "DIODE", "CAPACITOR",
    }
    assert calls[2]["measurements"]["Forward_Current_A"] == pytest.approx(0.00125)
    assert calls[3]["measurements"]["Leakage_Current_mA"] == pytest.approx(0.00125)
    assert len(history) == 1
    assert detail["screeningId"] == "SCR-TEST-2"
    assert summary["total_components"] == 4
    assert len(summary["component_lists"]["total"]) == 4
    assert summary["component_lists"]["total"][0]["screening_id"] == "SCR-TEST-2"
    assert summary["component_lists"]["review"] == []
    assert len(summary["latest_screening"]["results"]) == 4


def test_circuit_health_aggregates_component_model_decisions(monkeypatch, tmp_path):
    def fake_screen_component(**payload):
        component_type = payload["component_type"]
        anomaly_detected = component_type == "DIODE"
        decision = {
            "DIODE": "HIGH RISK",
            "RESISTOR": "HIGH DRIFT",
            "CAPACITOR": "REVIEW",
        }.get(component_type, "ACCEPTED")
        return {
            "anomaly_score": 10.0 if anomaly_detected else 1.0,
            "anomaly_threshold": 9.3,
            "anomaly_detected": anomaly_detected,
            "value_0h": payload["value_0h"],
            "value_24h": payload["value_24h"],
            "predicted_168h": payload["value_0h"] * 1.25,
            "drift": payload["value_0h"] * 0.25,
            "drift_percentage": 25.0,
            "decision": decision,
        }

    monkeypatch.setattr(trained_engine, "screen_component", fake_screen_component)
    initialize_test_database(monkeypatch, tmp_path)
    csv_bytes = make_csv([
        ("Q1", "mosfet"),
        ("R1", "resistor"),
        ("D1", "diode"),
        ("C1", "capacitor"),
    ]).encode()
    payload = asyncio.run(
        analyze_screening(
            file=UploadFile(filename="circuit.csv", file=io.BytesIO(csv_bytes)),
            csv_bytes=csv_bytes,
            mode="circuit",
            component_type=None,
            component_id=None,
            circuit_id="CIR-RISK",
            lot_id="",
            screening_id="SCR-RISK",
            user_email="test@example.com",
        )
    )

    assert payload["overall_health"] == "UNHEALTHY"
    assert [result["status"] for result in payload["results"]] == [
        "ACCEPTED / PASS",
        "REJECTED / FAIL",
        "REJECTED / FAIL",
        "REVIEW / AT-RISK",
    ]


def test_lot_mode_screens_each_same_type_item_and_returns_aggregate(monkeypatch, tmp_path):
    calls = install_fake_ml_service(monkeypatch)
    initialize_test_database(monkeypatch, tmp_path)
    csv_bytes = make_csv([
        ("R1", "resistor"),
        ("R2", "resistor"),
        ("R3", "resistor"),
    ]).encode()

    payload = asyncio.run(
        analyze_screening(
            file=UploadFile(filename="resistor-lot.csv", file=io.BytesIO(csv_bytes)),
            csv_bytes=csv_bytes,
            mode="lot",
            component_type="resistor",
            component_id=None,
            circuit_id=None,
            lot_id="LOT-1",
            screening_id="SCR-LOT-1",
            user_email="test@example.com",
        )
    )

    assert payload["mode"] == "lot"
    assert payload["circuit_id"] is None
    assert payload["lot_id"] == "LOT-1"
    assert payload["total_components"] == 3
    assert len(calls) == 3
    assert {call["component_type"] for call in calls} == {"RESISTOR"}
    assert [result["component_id"] for result in payload["results"]] == ["R1", "R2", "R3"]
    assert payload["lot_summary"] == {
        "lot_id": "LOT-1",
        "lot_ids": ["LOT-1"],
        "lot_count": 1,
        "total_items": 3,
        "accepted": 3,
        "review": 0,
        "rejected": 0,
        "overall_health": "HEALTHY",
        "aggregation": "Independent component results; Lot_ID is identifier metadata only, with no lot-relative comparisons.",
    }
    assert repository.get_screening("SCR-LOT-1")["lot_id"] == "LOT-1"


def test_frontend_upload_accepts_explicit_lot_mode(monkeypatch, tmp_path):
    calls = install_fake_ml_service(monkeypatch)
    initialize_test_database(monkeypatch, tmp_path)
    csv_bytes = make_csv([("R1", "resistor"), ("R2", "resistor")])
    csv_bytes = csv_bytes.replace("R2,resistor,LOT-1", "R2,resistor,LOT-2").encode()

    payload = asyncio.run(
        analyze_frontend_upload(
            file=UploadFile(filename="resistor-lot.csv", file=io.BytesIO(csv_bytes)),
            screening_id="SCR-LOT-FRONTEND",
            circuit_id="",
            lot_id="",
            component_type="resistor",
            screening_mode="lot",
            screening_type="Burn-In",
            user_email="test@example.com",
        )
    )

    assert payload["mode"] == "lot"
    assert payload["lot_id"] == ""
    assert payload["lot_ids"] == ["LOT-1", "LOT-2"]
    assert payload["lot_summary"]["total_items"] == 2
    assert payload["lot_summary"]["lot_count"] == 2
    assert len(calls) == 2


def test_lot_mode_rejects_mixed_types_and_duplicate_ids_but_keeps_lot_ids_as_metadata():
    from backend.validators.csv_validator import parse_and_validate_csv

    mixed_types = make_csv([("R1", "resistor"), ("D1", "diode")]).encode()
    with pytest.raises(ValueError, match="does not match the selected lot component type"):
        parse_and_validate_csv(
            mixed_types,
            mode="lot",
            component_type="resistor",
            lot_id="LOT-1",
        )

    duplicate_ids = make_csv([("R1", "resistor"), ("R1", "resistor")]).encode()
    with pytest.raises(ValueError, match="Duplicate component ID"):
        parse_and_validate_csv(
            duplicate_ids,
            mode="lot",
            component_type="resistor",
            lot_id="LOT-1",
        )

    different_lots = make_csv([("R1", "resistor"), ("R2", "resistor")])
    different_lots = different_lots.replace("R2,resistor,LOT-1", "R2,resistor,LOT-2").encode()
    records = parse_and_validate_csv(
        different_lots,
        mode="lot",
        component_type="resistor",
    )
    assert [record.lot_id for record in records] == ["LOT-1", "LOT-2"]


def test_lot_mode_accepts_dataset_resistor_voltage_aliases_and_title_case_headers():
    from backend.validators.csv_validator import parse_and_validate_csv

    csv_bytes = make_csv([("R1", "resistor"), ("R2", "resistor")])
    csv_bytes = csv_bytes.replace(
        "component_id,component_type,lot_id",
        "Component_ID,Component_Type,Lot_ID",
    ).replace(
        "Voltage_V_0h,Voltage_V_24h",
        "Voltage_V_Resistor_0h,Voltage_V_Resistor_24h",
    ).encode()
    records = parse_and_validate_csv(
        csv_bytes,
        mode="lot",
        component_type="RESISTOR",
    )

    assert len(records) == 2
    assert records[0].measurements["Voltage_V_0h"] == 1.25
    assert records[0].measurements["Voltage_V_24h"] == 1.25


def test_lot_mode_accepts_all_generated_component_dataset_headers_and_units():
    from backend.validators.csv_validator import parse_and_validate_csv

    cases = [
        (
            "mosfet",
            ("VGS_th_V_0h", "RDS_on_mOhm_0h", "VGS_th_V_24h", "RDS_on_mOhm_24h"),
            {"VGSth_V_0h": 3.2, "RDSon_mOhm_0h": 45.0, "VGSth_V_24h": 3.1, "RDSon_mOhm_24h": 46.0},
        ),
        (
            "diode",
            (
                "Forward_Voltage_V_0h", "Forward_Current_A_0h",
                "Reverse_Leakage_Current_uA_0h", "Reverse_Voltage_V_0h",
                "Forward_Voltage_V_24h", "Forward_Current_A_24h",
                "Reverse_Leakage_Current_uA_24h", "Reverse_Voltage_V_24h",
            ),
            {
                "ForwardVoltage_V_0h": 0.68, "ForwardCurrent_mA_0h": 20.0,
                "ReverseLeakage_uA_0h": 1.2, "ReverseVoltage_V_0h": 5.0,
                "ForwardVoltage_V_24h": 0.69, "ForwardCurrent_mA_24h": 19.8,
                "ReverseLeakage_uA_24h": 1.4, "ReverseVoltage_V_24h": 5.1,
            },
        ),
        (
            "capacitor",
            (
                "Leakage_Current_mA_0h", "Voltage_V_Capacitor_0h",
                "Leakage_Current_mA_24h", "Voltage_V_Capacitor_24h",
            ),
            {
                "LeakageCurrent_uA_0h": 3.5, "Voltage_V_0h": 5.0,
                "LeakageCurrent_uA_24h": 3.8, "Voltage_V_24h": 5.1,
            },
        ),
    ]

    for component_type, alias_columns, expected in cases:
        headers = ["Component_ID", "Component_Type", "Lot_ID", *SCHEMAS[component_type]]
        headers = [
            {
                "VGSth_V_0h": "VGS_th_V_0h",
                "RDSon_mOhm_0h": "RDS_on_mOhm_0h",
                "VGSth_V_24h": "VGS_th_V_24h",
                "RDSon_mOhm_24h": "RDS_on_mOhm_24h",
                "ForwardVoltage_V_0h": "Forward_Voltage_V_0h",
                "ForwardCurrent_mA_0h": "Forward_Current_A_0h",
                "ReverseLeakage_uA_0h": "Reverse_Leakage_Current_uA_0h",
                "ReverseVoltage_V_0h": "Reverse_Voltage_V_0h",
                "ForwardVoltage_V_24h": "Forward_Voltage_V_24h",
                "ForwardCurrent_mA_24h": "Forward_Current_A_24h",
                "ReverseLeakage_uA_24h": "Reverse_Leakage_Current_uA_24h",
                "ReverseVoltage_V_24h": "Reverse_Voltage_V_24h",
                "LeakageCurrent_uA_0h": "Leakage_Current_mA_0h",
                "Voltage_V_0h": "Voltage_V_Capacitor_0h",
                "LeakageCurrent_uA_24h": "Leakage_Current_mA_24h",
                "Voltage_V_24h": "Voltage_V_Capacitor_24h",
            }.get(column, column)
            for column in headers
        ]
        headers.extend(column for column in alias_columns if column not in headers)
        row = {column: "1.0" for column in headers}
        row.update({
            "Component_ID": "BATCH-1",
            "Component_Type": component_type.upper(),
            "Lot_ID": "LOT-X",
        })
        row.update({column: str(value) for column, value in {
            "VGS_th_V_0h": 3.2, "RDS_on_mOhm_0h": 45.0,
            "VGS_th_V_24h": 3.1, "RDS_on_mOhm_24h": 46.0,
            "Forward_Voltage_V_0h": 0.68, "Forward_Current_A_0h": 0.02,
            "Reverse_Leakage_Current_uA_0h": 1.2, "Reverse_Voltage_V_0h": 5.0,
            "Forward_Voltage_V_24h": 0.69, "Forward_Current_A_24h": 0.0198,
            "Reverse_Leakage_Current_uA_24h": 1.4, "Reverse_Voltage_V_24h": 5.1,
            "Leakage_Current_mA_0h": 0.0035, "Voltage_V_Capacitor_0h": 5.0,
            "Leakage_Current_mA_24h": 0.0038, "Voltage_V_Capacitor_24h": 5.1,
        }.items() if column in headers})
        stream = io.StringIO()
        writer = csv.DictWriter(stream, fieldnames=headers)
        writer.writeheader()
        writer.writerow(row)

        record = parse_and_validate_csv(
            stream.getvalue().encode(),
            mode="lot",
            component_type=component_type,
        )[0]
        for column, value in expected.items():
            assert record.measurements[column] == pytest.approx(value)


def test_current_screening_frontend_compatibility_route_infers_single_component(monkeypatch, tmp_path):
    install_fake_ml_service(monkeypatch)
    initialize_test_database(monkeypatch, tmp_path)
    csv_bytes = make_csv([("Q1", "mosfet")]).encode()
    payload = asyncio.run(
        analyze_frontend_upload(
            file=UploadFile(filename="single.csv", file=io.BytesIO(csv_bytes)),
            screening_id="SCR-COMPAT",
            circuit_id="",
            lot_id="LOT-1",
            screening_type="Burn-In",
            user_email="test@example.com",
        )
    )
    assert payload["success"] is True
    assert payload["mode"] == "single"
    assert payload["results"][0]["component_type"] == "mosfet"


def test_invalid_measurements_and_single_row_count_are_rejected():
    from backend.validators.csv_validator import parse_and_validate_csv

    with pytest.raises(ValueError, match="exactly one data row"):
        parse_and_validate_csv(
            make_csv([("Q1", "mosfet"), ("Q2", "mosfet")]).encode(),
            mode="single",
            component_type="mosfet",
            component_id="Q1",
        )

    invalid_csv = make_csv([("Q1", "mosfet")]).replace("Q1,mosfet,LOT-1,1.25", "Q1,mosfet,LOT-1,NaN", 1)
    with pytest.raises(ValueError, match="non-finite"):
        parse_and_validate_csv(
            invalid_csv.encode(),
            mode="single",
            component_type="mosfet",
            component_id="Q1",
        )

    with pytest.raises(ValueError, match="CSV format is invalid"):
        parse_and_validate_csv(b'component_id,component_type\n"Q1,mosfet', mode="circuit", circuit_id="C1")


def test_frontend_module_endpoints_return_trained_results(monkeypatch, tmp_path):
    install_fake_ml_service(monkeypatch)
    initialize_test_database(monkeypatch, tmp_path)
    csv_bytes = make_csv([("Q1", "mosfet")]).encode()
    module_a = analyze_module(csv_bytes, "module_a")
    module_b = analyze_module(csv_bytes, "module_b")
    assert module_a["review_components"] == 0
    assert module_a["results"][0]["score"] == 1.0
    assert module_b["review_count"] == 0
    assert module_b["prediction_count"] == 1
    assert module_b["results"][0]["risk"] == "Normal"
    assert module_b["results"][0]["predicted_168h"] is not None


def test_trained_ml_client_uses_screen_component_contract(monkeypatch):
    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self):
            return b'{"success":true,"result":{"decision":"ACCEPTED"}}'

    captured = {}

    def fake_urlopen(request, timeout):
        captured["request"] = request
        captured["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr(trained_ml_client, "urlopen", fake_urlopen)
    monkeypatch.setenv("VYOMIX_ML_SERVICE_URL", "http://127.0.0.1:8001/screen-component")
    result = trained_ml_client.screen_component(
        component_type="MOSFET",
        measurements={"IDSS_uA": 1.2},
        value_0h=1.0,
        value_24h=1.1,
    )

    assert result == {"decision": "ACCEPTED"}
    assert captured["request"].full_url.endswith("/screen-component")
    assert json.loads(captured["request"].data) == {
        "component_type": "MOSFET",
        "measurements": {"IDSS_uA": 1.2},
        "value_0h": 1.0,
        "value_24h": 1.1,
    }
    assert captured["timeout"] == 30
