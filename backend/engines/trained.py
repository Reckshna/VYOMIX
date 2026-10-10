from collections.abc import Mapping
from math import isfinite
from typing import Any

from fastapi import HTTPException

from backend.engines.base import ComponentEngine
from backend.models.screening import ComponentRecord, ModuleAResult, ModuleBResult
from backend.services.trained_ml_client import screen_component

COMPONENT_CONFIG: dict[str, dict[str, Any]] = {
    "mosfet": {
        "ml_type": "MOSFET",
        "features": (
            ("IGSS_uA", "IGSS_uA_0h", 1.0),
            ("IDSS_uA", "IDSS_uA_0h", 1.0),
            ("VGS_th_V", "VGSth_V_0h", 1.0),
            ("RDS_on_mOhm", "RDSon_mOhm_0h", 1.0),
        ),
        "primary": "IDSS_uA",
    },
    "resistor": {
        "ml_type": "RESISTOR",
        "features": (
            ("Resistance_Ohm", "Resistance_Ohm_0h", 1.0),
            ("Voltage_V_Resistor", "Voltage_V_0h", 1.0),
            ("Current_A", "Current_A_0h", 1.0),
            ("Power_W", "Power_W_0h", 1.0),
        ),
        "primary": "Resistance_Ohm",
    },
    "diode": {
        "ml_type": "DIODE",
        "features": (
            ("Forward_Voltage_V", "ForwardVoltage_V_0h", 1.0),
            ("Forward_Current_A", "ForwardCurrent_mA_0h", 0.001),
            ("Reverse_Leakage_Current_uA", "ReverseLeakage_uA_0h", 1.0),
            ("Reverse_Voltage_V", "ReverseVoltage_V_0h", 1.0),
        ),
        "primary": "ReverseLeakage_uA",
    },
    "capacitor": {
        "ml_type": "CAPACITOR",
        "features": (
            ("Capacitance_uF", "Capacitance_uF_0h", 1.0),
            ("ESR_Ohm", "ESR_Ohm_0h", 1.0),
            ("Leakage_Current_mA", "LeakageCurrent_uA_0h", 0.001),
            ("Voltage_V_Capacitor", "Voltage_V_0h", 1.0),
        ),
        "primary": "ESR_Ohm",
    },
}

RISK_POLICY_NOTE = (
    "The 10% review and 20% high-drift cutoffs are demo policy thresholds, "
    "not experimentally validated engineering limits."
)


class TrainedComponentEngine(ComponentEngine):
    component_type: str

    def run_module_a(self, component: ComponentRecord) -> ModuleAResult:
        return self.run_screening(component)[0]

    def run_module_b(self, component: ComponentRecord) -> ModuleBResult:
        return self.run_screening(component)[1]

    def run_screening(
        self,
        component: ComponentRecord,
    ) -> tuple[ModuleAResult, ModuleBResult]:
        config = COMPONENT_CONFIG[component.component_type]
        features = {
            name: component.measurements[column] * multiplier
            for name, column, multiplier in config["features"]
        }
        primary = config["primary"]
        values = [
            component.measurements[f"{primary}_{hour}h"]
            for hour in (0, 24)
        ]
        result = screen_component(
            component_type=config["ml_type"],
            measurements=features,
            value_0h=values[0],
            value_24h=values[1],
        )

        try:
            anomaly_score = float(result["anomaly_score"])
            anomaly_threshold = float(result["anomaly_threshold"])
            predicted_168h = float(result["predicted_168h"])
            drift = float(result["drift"])
            drift_percentage = float(result["drift_percentage"])
            anomaly_detected = result["anomaly_detected"]
            decision = str(result["decision"]).upper()
        except (KeyError, TypeError, ValueError) as error:
            raise HTTPException(
                status_code=502,
                detail="Trained ML service response is missing valid model results.",
            ) from error

        if not all(isfinite(value) for value in (
            anomaly_score, anomaly_threshold, predicted_168h, drift, drift_percentage
        )):
            raise HTTPException(
                status_code=502,
                detail="Trained ML service returned non-finite model results.",
            )
        if not isinstance(anomaly_detected, bool):
            raise HTTPException(
                status_code=502,
                detail="Trained ML service returned an invalid anomaly classification.",
            )
        if decision not in {"HIGH RISK", "HIGH DRIFT", "REVIEW", "ACCEPTED"}:
            raise HTTPException(
                status_code=502,
                detail="Trained ML service returned an unsupported risk decision.",
            )

        module_a = ModuleAResult(
            status="Anomaly" if anomaly_detected else "Normal",
            explanation=(
                f"Component-specific GMM anomaly score {anomaly_score:.6f} "
                f"{'exceeds' if anomaly_detected else 'does not exceed'} "
                f"the threshold {anomaly_threshold:.6f}."
            ),
            score=anomaly_score,
            threshold=anomaly_threshold,
            details={
                "method": "Component-specific scaler and Gaussian Mixture Model",
                "features": features,
            },
        )

        risk = (
            "High" if drift_percentage >= 20
            else "Review" if drift_percentage >= 10
            else "Normal"
        )
        module_b = ModuleBResult(
            status="High-Risk" if risk == "High" else "Review" if risk == "Review" else "Normal",
            risk=risk,
            explanation=(
                f"Predicted 168h primary value is {predicted_168h:.6f}; "
                f"absolute drift is {drift_percentage:.2f}%. {RISK_POLICY_NOTE}"
            ),
            predicted_168h=predicted_168h,
            measurements={
                "value_0h": values[0],
                "value_24h": values[1],
                "predicted_168h": predicted_168h,
                "drift": drift,
                "drift_percentage": drift_percentage,
                "prediction_method": "Component-specific regression model",
                "risk_policy": RISK_POLICY_NOTE,
            },
            predictions={"Primary_Value_168h": predicted_168h},
            details={"decision": decision},
        )
        return module_a, module_b
