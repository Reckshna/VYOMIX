from fastapi import FastAPI, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import csv
import io
import os
import requests
from typing import Dict, List


# =========================================================
# FASTAPI APP
# =========================================================

app = FastAPI(
    title="VYOMIX ML Backend",
    description="AI backend for VYOMIX component screening",
    version="3.0.0"
)


# =========================================================
# CORS
# =========================================================

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# =========================================================
# TRAINED ML API
# =========================================================

ML_MODEL_API = os.environ.get("VYOMIX_ML_API_URL", "http://127.0.0.1:8001").rstrip("/")


# =========================================================
# COMPONENT TYPES
# =========================================================

SUPPORTED_COMPONENT_TYPES = {
    "mosfet",
    "resistor",
    "diode",
    "capacitor"
}


# =========================================================
# COMPONENT MEASUREMENT COLUMNS
# =========================================================

COMPONENT_MEASUREMENTS = {

    "mosfet": [
        "IGSS_uA",
        "IDSS_uA",
        "VGS_th_V",
        "RDS_on_mOhm"
    ],

    "resistor": [
        "Resistance_Ohm",
        "Voltage_V_Resistor",
        "Current_A",
        "Power_W"
    ],

    "diode": [
        "Forward_Voltage_V",
        "Forward_Current_A",
        "Reverse_Leakage_Current_uA",
        "Reverse_Voltage_V"
    ],

    "capacitor": [
        "Capacitance_uF",
        "ESR_Ohm",
        "Leakage_Current_mA",
        "Voltage_V_Capacitor"
    ]
}


# =========================================================
# JSON INPUT
# =========================================================

class ModelInput(BaseModel):
    values: List[float]


# =========================================================
# HELPER FUNCTIONS
# =========================================================

def normalize_component_type(value):

    value = str(value or "").strip().lower()

    if "mos" in value:
        return "mosfet"

    if "res" in value:
        return "resistor"

    if "diode" in value:
        return "diode"

    if "capac" in value:
        return "capacitor"

    return value


def safe_float(value):

    if value is None or value == "":
        raise ValueError("Missing numeric value.")

    number = float(value)

    if number != number:
        raise ValueError("Invalid numeric value.")

    return number


def get_component_id(row, index=0):

    return (
        row.get("Component_ID")
        or row.get("component_id")
        or row.get("Part_ID")
        or row.get("part_id")
        or row.get("ID")
        or row.get("id")
        or f"Component-{index + 1}"
    )


def get_component_type(row):

    return normalize_component_type(
        row.get("Component_Type")
        or row.get("component_type")
        or row.get("Type")
        or row.get("type")
        or row.get("Component")
        or row.get("component")
    )


def get_lot_id(row):

    return (
        row.get("Lot_ID")
        or row.get("lot_id")
        or row.get("Lot")
        or row.get("lot")
        or row.get("Batch_ID")
        or row.get("batch_id")
        or "-"
    )


def get_time(row):

    value = (
        row.get("Time_h")
        or row.get("time_h")
        or row.get("Time")
        or row.get("time")
    )

    if value == "":
        return None

    try:
        return float(value)
    except Exception:
        return None


# =========================================================
# CSV READER
# =========================================================

async def read_csv_file(file):

    if not file.filename:
        raise ValueError("No file was selected.")

    if not file.filename.lower().endswith(".csv"):
        raise ValueError("Please upload a CSV file.")

    file_bytes = await file.read()

    text = file_bytes.decode("utf-8-sig")

    reader = csv.DictReader(
        io.StringIO(text)
    )

    raw_rows = list(reader)

    if not raw_rows:
        raise ValueError(
            "CSV file contains no component records."
        )

    rows = []

    for raw_row in raw_rows:

        row = {}

        for key, value in raw_row.items():

            if key is None:
                continue

            clean_key = (
                key.strip()
                .lstrip("\ufeff")
            )

            row[clean_key] = (
                value or ""
            ).strip()

        rows.append(row)

    return rows


# =========================================================
# CHECK DATASET FORMAT
# =========================================================

def is_long_format(rows):

    if not rows:
        return False

    return (
        "Time_h" in rows[0]
        and "Primary_Value" in rows[0]
        and "Component_ID" in rows[0]
        and "Component_Type" in rows[0]
    )


# =========================================================
# CSV VALIDATION
# =========================================================

def validate_screening_rows(rows):

    errors = []
    warnings = []

    if not rows:
        return {
            "valid": False,
            "errors": ["CSV contains no rows."],
            "warnings": [],
            "row_count": 0,
            "component_count": 0,
            "component_types": [],
            "duplicate_ids": []
        }

    # =====================================================
    # LONG FORMAT
    # =====================================================

    if is_long_format(rows):

        required_columns = [
            "Component_ID",
            "Component_Type",
            "Lot_ID",
            "Time_h",
            "Primary_Value"
        ]

        for column in required_columns:

            if column not in rows[0]:

                errors.append(
                    f"Missing required column: {column}"
                )

        component_ids = set()
        component_types = set()

        grouped = {}

        for index, row in enumerate(rows):

            component_id = get_component_id(
                row,
                index
            )

            component_type = get_component_type(row)

            component_ids.add(component_id)
            component_types.add(component_type)

            if component_type not in SUPPORTED_COMPONENT_TYPES:

                errors.append(
                    f"{component_id}: unsupported component type."
                )

                continue

            time_h = get_time(row)

            if time_h is None:

                errors.append(
                    f"{component_id}: invalid Time_h."
                )

                continue

            try:
                safe_float(row.get("Primary_Value"))
            except Exception:

                errors.append(
                    f"{component_id}: invalid Primary_Value."
                )

            key = component_id

            if key not in grouped:
                grouped[key] = []

            grouped[key].append(time_h)

        # Check required time points

        for component_id, times in grouped.items():

            required_times = {0.0, 24.0, 96.0}

            available = set(times)

            missing_times = (
                required_times - available
            )

            if missing_times:

                errors.append(
                    f"{component_id}: missing required "
                    f"time points {sorted(missing_times)}."
                )

        return {

            "valid": len(errors) == 0,

            "errors": errors,

            "warnings": warnings,

            "row_count": len(rows),

            "component_count": len(
                component_ids
            ),

            "component_types": sorted(
                component_types
            ),

            "duplicate_ids": []

        }

    # =====================================================
    # OLD/WIDE FORMAT
    # =====================================================

    errors.append(
        "Unsupported CSV format. "
        "VYOMIX screening requires the long-format dataset "
        "with Time_h and Primary_Value columns."
    )

    return {

        "valid": False,

        "errors": errors,

        "warnings": warnings,

        "row_count": len(rows),

        "component_count": 0,

        "component_types": [],

        "duplicate_ids": []

    }


# =========================================================
# GROUP COMPONENT RECORDS
# =========================================================

def group_component_rows(rows):

    grouped = {}

    for index, row in enumerate(rows):

        component_id = get_component_id(
            row,
            index
        )

        if component_id not in grouped:

            grouped[component_id] = []

        grouped[component_id].append(row)

    return grouped


# =========================================================
# FIND ROW AT TIME
# =========================================================

def find_time_row(component_rows, target_time):

    for row in component_rows:

        time_h = get_time(row)

        if time_h == target_time:
            return row

    return None


# =========================================================
# BUILD MEASUREMENTS FOR MODULE A
# =========================================================

def build_measurements(
    component_type,
    row_0h
):

    fields = COMPONENT_MEASUREMENTS[
        component_type
    ]

    measurements = {}

    for field in fields:

        value = row_0h.get(field)

        measurements[field] = safe_float(value)

    return measurements


# =========================================================
# GET PRIMARY VALUE
# =========================================================

def get_primary_value(row):

    # Primary_Value is preferred

    if row.get("Primary_Value") not in (
        None,
        ""
    ):

        return safe_float(
            row["Primary_Value"]
        )

    # Fallback: determine primary parameter

    parameter = str(
        row.get("Primary_Parameter", "")
    ).strip()

    if parameter and parameter in row:

        return safe_float(
            row[parameter]
        )

    raise ValueError(
        "Primary_Value is missing."
    )


# =========================================================
# CALL TRAINED ML API
# =========================================================

def call_trained_ml_api(
    component_type,
    measurements,
    value_0h,
    value_24h
):

    payload = {

        "component_type":
            component_type.upper(),

        "measurements":
            measurements,

        "value_0h":
            value_0h,

        "value_24h":
            value_24h

    }

    try:

        response = requests.post(
            f"{ML_MODEL_API}/screen-component",
            json=payload,
            timeout=30
        )

    except requests.RequestException as error:

        raise RuntimeError(
            "Could not connect to trained ML API "
            f"at {ML_MODEL_API}. "
            f"Make sure api.py is running on port 8000. "
            f"Error: {error}"
        )

    if response.status_code != 200:

        raise RuntimeError(
            f"ML API returned HTTP "
            f"{response.status_code}: "
            f"{response.text}"
        )

    data = response.json()

    if not data.get("success"):

        raise RuntimeError(
            data.get(
                "detail",
                "ML API returned an unsuccessful response."
            )
        )

    return data["result"]


# =========================================================
# MODULE A RESULT
# =========================================================

def build_module_a_result(
    ml_result
):

    anomaly_detected = (
        ml_result["anomaly_detected"]
    )

    if anomaly_detected:

        status = "Anomaly"

        explanation = (
            f"Dynamic anomaly detected. "
            f"Anomaly score "
            f"{ml_result['anomaly_score']:.4f} "
            f"exceeds the component-specific "
            f"trained threshold."
        )

    else:

        status = "Normal"

        explanation = (
            f"No dynamic anomaly detected. "
            f"Anomaly score "
            f"{ml_result['anomaly_score']:.4f} "
            f"is within the trained normal range."
        )

    return {

        "status":
            status,

        "score":
            round(
                ml_result["anomaly_score"],
                4
            ),

        "threshold":
            round(
                ml_result["anomaly_threshold"],
                4
            ),

        "method":
            "Type-specific Gaussian Mixture Model",

        "explanation":
            explanation

    }


# =========================================================
# MODULE B RESULT
# =========================================================

def classify_module_b_risk(ml_result):
    decision = str(ml_result.get("decision", "")).upper()
    if decision in {"HIGH RISK", "HIGH DRIFT"}:
        return "High"
    if decision == "REVIEW":
        return "Review"

    drift_percentage = ml_result.get("drift_percentage")
    if drift_percentage is None:
        value_0h = abs(float(ml_result.get("value_0h", 0)))
        drift = abs(float(ml_result.get("drift", 0)))
        drift_percentage = (drift / value_0h * 100) if value_0h else (0 if drift == 0 else float("inf"))
    if drift_percentage >= 20:
        return "High"
    if drift_percentage >= 10:
        return "Review"
    return "Normal"


def build_module_b_result(
    ml_result
):

    risk = classify_module_b_risk(ml_result)
    status = "High-Risk" if risk == "High" else "Review" if risk == "Review" else "Normal"

    drift_percentage = (
        ml_result["drift_percentage"]
    )

    explanation = (
        f"Predicted 168h value is "
        f"{ml_result['predicted_168h']:.6f}. "
        f"Predicted drift from 0h is "
        f"{drift_percentage:.2f}%."
    )

    return {

        "status":
            status,

        "risk":
            risk,

        "predictions": {

            "predicted_168h":
                round(
                    ml_result["predicted_168h"],
                    6
                )

        },

        "measurements": {

            "value_0h":
                round(
                    ml_result["value_0h"],
                    6
                ),

            "value_24h":
                round(
                    ml_result["value_24h"],
                    6
                ),

            "predicted_168h":
                round(
                    ml_result["predicted_168h"],
                    6
                ),

            "drift":
                round(
                    ml_result["drift"],
                    6
                ),

            "drift_percentage":
                round(
                    drift_percentage,
                    2
                )

        },

        "method":
            "Type-specific regression-based 168h prediction",

        "explanation":
            explanation

    }


# =========================================================
# FINAL COMPONENT DECISION
# =========================================================

def determine_final_component_status(
    module_a,
    module_b
):

    if module_a["status"] == "Anomaly":

        return (
            "Rejected",
            "Module A detected dynamic abnormal behaviour."
        )

    if module_b["status"] == "High-Risk":

        return (
            "Rejected",
            "Module B predicts high future drift risk."
        )

    if module_b["status"] == "Review":

        return (
            "Review",
            "Module B predicts review-level future drift."
        )

    return (
        "Accepted",
        "No dynamic anomaly or high predicted drift was detected."
    )


# =========================================================
# CIRCUIT STATUS
# =========================================================

def determine_circuit_status(
    component_results
):

    statuses = [
        item["final_status"]
        for item in component_results
    ]

    if "Rejected" in statuses:
        return "Rejected"

    if "Review" in statuses:
        return "Review"

    if statuses and all(
        status == "Accepted"
        for status in statuses
    ):
        return "Accepted"

    return "Review"


# =========================================================
# HOME
# =========================================================

@app.get("/")
def home():

    return {

        "success": True,

        "message":
            "VYOMIX ML Backend is working.",

        "version":
            "3.0.0",

        "trained_ml_api":
            ML_MODEL_API,

        "endpoints": {

            "screening":
                "/screening/analyze",

            "health":
                "/health"

        }

    }


# =========================================================
# HEALTH
# =========================================================

@app.get("/health")
def health():

    ml_api_status = "unknown"

    try:

        response = requests.get(
            f"{ML_MODEL_API}/",
            timeout=5
        )

        if response.status_code == 200:
            ml_api_status = "online"

        else:
            ml_api_status = "error"

    except Exception:

        ml_api_status = "offline"

    return {

        "success":
            True,

        "status":
            "healthy",

        "service":
            "VYOMIX ML Backend",

        "version":
            "3.0.0",

        "trained_ml_api":
            ml_api_status

    }


# =========================================================
# COMPLETE SCREENING
# =========================================================

@app.post("/screening/analyze")
async def screening_analyze(

    file: UploadFile = File(...),

    screening_id: str = "",

    circuit_id: str = "",

    lot_id: str = "",

    screening_type: str = "Burn-In"

):

    try:

        # =================================================
        # READ CSV
        # =================================================

        rows = await read_csv_file(file)

        # =================================================
        # VALIDATE
        # =================================================

        validation = validate_screening_rows(rows)

        if not validation["valid"]:

            return {

                "success":
                    False,

                "message":
                    "CSV validation failed.",

                "validation":
                    validation

            }

        # =================================================
        # GROUP COMPONENTS
        # =================================================

        grouped = group_component_rows(rows)

        component_results = []

        # =================================================
        # ANALYZE EACH COMPONENT
        # =================================================

        for index, (
            component_id,
            component_rows
        ) in enumerate(grouped.items()):

            try:

                # -----------------------------------------
                # BASIC INFORMATION
                # -----------------------------------------

                first_row = component_rows[0]

                component_type = get_component_type(
                    first_row
                )

                component_lot = get_lot_id(
                    first_row
                )

                if component_lot == "-":
                    component_lot = lot_id

                # -----------------------------------------
                # GET REQUIRED TIME POINTS
                # -----------------------------------------

                row_0h = find_time_row(
                    component_rows,
                    0.0
                )

                row_24h = find_time_row(
                    component_rows,
                    24.0
                )

                if not row_0h:
                    raise ValueError(
                        "0h measurement is missing."
                    )

                if not row_24h:
                    raise ValueError(
                        "24h measurement is missing."
                    )

                # -----------------------------------------
                # MODULE A MEASUREMENTS
                # -----------------------------------------

                measurements = build_measurements(
                    component_type,
                    row_0h
                )

                # -----------------------------------------
                # MODULE B VALUES
                # -----------------------------------------

                value_0h = get_primary_value(
                    row_0h
                )

                value_24h = get_primary_value(
                    row_24h
                )

                # -----------------------------------------
                # CALL TRAINED MODEL
                # -----------------------------------------

                ml_result = call_trained_ml_api(

                    component_type=
                        component_type,

                    measurements=
                        measurements,

                    value_0h=
                        value_0h,

                    value_24h=
                        value_24h

                )

                # -----------------------------------------
                # MODULE A
                # -----------------------------------------

                module_a = build_module_a_result(
                    ml_result
                )

                # -----------------------------------------
                # MODULE B
                # -----------------------------------------

                module_b = build_module_b_result(
                    ml_result
                )

                # -----------------------------------------
                # FINAL DECISION
                # -----------------------------------------

                final_status, reason = (
                    determine_final_component_status(
                        module_a,
                        module_b
                    )
                )

                # -----------------------------------------
                # RESULT
                # -----------------------------------------

                component_results.append({

                    "component_id":
                        component_id,

                    "component_type":
                        component_type,

                    "circuit_id":
                        circuit_id,

                    "lot_id":
                        component_lot,

                    "module_a":
                        module_a,

                    "module_b":
                        module_b,

                    "final_status":
                        final_status,

                    "reason":
                        reason

                })

            except Exception as error:

                # -----------------------------------------
                # COMPONENT PROCESSING ERROR
                # -----------------------------------------

                component_results.append({

                    "component_id":
                        component_id,

                    "component_type":
                        get_component_type(
                            component_rows[0]
                        ),

                    "circuit_id":
                        circuit_id,

                    "lot_id":
                        get_lot_id(
                            component_rows[0]
                        ),

                    "module_a": {

                        "status":
                            "Review",

                        "score":
                            None,

                        "threshold":
                            None,

                        "method":
                            "Trained ML API",

                        "explanation":
                            str(error)

                    },

                    "module_b": {

                        "status":
                            "Review",

                        "risk":
                            "Review",

                        "predictions":
                            {},

                        "measurements":
                            None,

                        "method":
                            "Trained ML API",

                        "explanation":
                            str(error)

                    },

                    "final_status":
                        "Review",

                    "reason":
                        f"Component could not be processed: {error}"

                })

        # =================================================
        # CIRCUIT STATUS
        # =================================================

        circuit_status = determine_circuit_status(
            component_results
        )

        # =================================================
        # COUNTS
        # =================================================

        accepted_count = sum(

            1
            for item in component_results
            if item["final_status"] == "Accepted"

        )

        review_count = sum(

            1
            for item in component_results
            if item["final_status"] == "Review"

        )

        rejected_count = sum(

            1
            for item in component_results
            if item["final_status"] == "Rejected"

        )

        # =================================================
        # RESPONSE
        # =================================================

        return {

            "success":
                True,

            "screening_id":
                screening_id,

            "circuit_id":
                circuit_id,

            "lot_id":
                lot_id,

            "screening_type":
                screening_type,

            "filename":
                file.filename,

            "total_components":
                len(component_results),

            "accepted_components":
                accepted_count,

            "review_components":
                review_count,

            "rejected_components":
                rejected_count,

            "circuit_status":
                circuit_status,

            "validation":
                validation,

            "results":
                component_results

        }

    except Exception as error:

        return {

            "success":
                False,

            "message":
                str(error)

        }


# =========================================================
# SIMPLE MODULE A ENDPOINT
# =========================================================

@app.post("/module-a")
async def module_a(
    file: UploadFile = File(...)
):

    result = await screening_analyze(
        file=file
    )

    if not result.get("success"):

        return result

    results = []

    for item in result["results"]:

        results.append({

            "component_id":
                item["component_id"],

            "component_type":
                item["component_type"],

            **item["module_a"]

        })

    return {

        "success":
            True,

        "module":
            "Module A",

        "total_components":
            len(results),

        "results":
            results

    }


# =========================================================
# SIMPLE MODULE B ENDPOINT
# =========================================================

@app.post("/module-b/analyze")
async def module_b(
    file: UploadFile = File(...)
):

    result = await screening_analyze(
        file=file
    )

    if not result.get("success"):

        return result

    results = []

    for item in result["results"]:

        results.append({

            "component_id":
                item["component_id"],

            "component_type":
                item["component_type"],

            **item["module_b"]

        })

    return {

        "success":
            True,

        "module":
            "Module B",

        "total_components":
            len(results),

        "results":
            results

    }