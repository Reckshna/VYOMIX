# VYOMIX screening API

This is the component-aware screening service used by the current frontend.
It calls the trained component ML service for Module A anomaly detection and
Module B forecasting, then stores component and circuit screening results.

## Run

From the repository root, start the screening service with:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.api.main:app --reload --port 8003
```

The frontend authentication service runs on port `8000`, the trained component
model API runs on port `8001`, and this screening service (including history
and summary APIs) runs on port `8003`. App launchers start all three services.
The model workspace defaults to the sibling `VYOMIX_ML` directory; set
`VYOMIX_ML_ROOT` if it is elsewhere. Set `VYOMIX_ML_SERVICE_URL` to override
the trained model API endpoint.

The screening database is created at `backend/data/screenings.sqlite3`. Set
`VYOMIX_SCREENINGS_DATABASE` to use another SQLite path.

## Screening API

The primary upload routes are:

- `POST /screening/single`: multipart fields `file`, `component_type`,
  `component_id`, and optional `lot_id`, `screening_id`, and `user_email`.
- `POST /screening/circuit`: multipart fields `file`, `circuit_id`, and
  optional `lot_id`, `screening_id`, and `user_email`.
- `POST /analysis-runs`: JSON Module A or Module B results for a standalone run.
- `GET /analysis-runs?user_email=...`: standalone module runs not yet part of a
  completed combined screening.
- `GET /screenings` and `GET /screenings/{screening_id}`.
- `GET /screenings/summary?user_email=...`.

Upload routes return JSON with `success`, screening metadata, `results`,
`module_a`, `module_b`, component counts, and `overall_health`. Every component
result contains its type, both module results, final status, and explanation.
The response shapes consumed by the current combined, Module A, Module B,
history, dashboard, and reports screens are also provided.
Module A and Module B pages save their results independently, so standalone
runs appear in History, Dashboard, and Reports. When both modules complete
under the same screening ID, the combined screening is shown in place of those
standalone records to avoid duplicate history entries.

CSV measurement column names and types match the frontend validator. Each
component row requires measurements at 0h and 24h. Lot / Batch mode accepts
multiple rows of one selected component type, requires a unique component ID
per row, and screens each independently before returning aggregate counts.
Rows may contain one or multiple Lot_ID values; these are retained as
identifiers only and never used for cross-item comparisons. Resistor
`Voltage_V_Resistor_0h/24h` headers are accepted as aliases for
`Voltage_V_0h/24h`. Additional timepoint columns such as 96h or 168h are
allowed but are not required for screening. Single-component CSVs contain one
data record; circuit CSVs contain one component per record and must include
component IDs and types. Uploads are limited to 10 MiB and 5,000 component rows.

## Model flow and decisions

The registry in `engines/registry.py` selects the component-specific pipeline.
The screening API sends each component to `POST /screen-component` on the
trained ML service, which applies that type's scaler, GMM, anomaly threshold,
and regression model. It supplies the mapped 0h measurements to Module A and
the configured primary 0h and 24h values to Module B's early-screening model.
The component-specific regression predicts the primary 168h value. The returned
168h prediction and model decision are persisted with the screening.

Module B primary measurements are MOSFET `IDSS_uA`, resistor
`Resistance_Ohm`, diode `ReverseLeakage_uA`, and capacitor `ESR_Ohm`.
Frontend diode current in mA and capacitor leakage in uA are converted to the
units expected by their Module A feature models.

The ML service's 10% review and 20% high-drift thresholds are demo policy
values, not experimentally calibrated engineering limits. Circuit health is
aggregated from component results; no circuit-level electrical model is
invented.
