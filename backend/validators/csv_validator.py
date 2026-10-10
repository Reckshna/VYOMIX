import csv
import io
import math
from collections import Counter

from backend.models.screening import ComponentRecord

COMPONENT_SCHEMAS: dict[str, tuple[str, ...]] = {
    "mosfet": (
        "IGSS_uA_0h", "IGSS_uA_24h", "IDSS_uA_0h", "IDSS_uA_24h",
        "VGSth_V_0h", "VGSth_V_24h", "RDSon_mOhm_0h", "RDSon_mOhm_24h",
    ),
    "resistor": (
        "Resistance_Ohm_0h", "Resistance_Ohm_24h", "Voltage_V_0h", "Voltage_V_24h",
        "Current_A_0h", "Current_A_24h", "Power_W_0h", "Power_W_24h",
    ),
    "diode": (
        "ForwardVoltage_V_0h", "ForwardVoltage_V_24h",
        "ForwardCurrent_mA_0h", "ForwardCurrent_mA_24h",
        "ReverseLeakage_uA_0h", "ReverseLeakage_uA_24h",
        "ReverseVoltage_V_0h", "ReverseVoltage_V_24h",
    ),
    "capacitor": (
        "Capacitance_uF_0h", "Capacitance_uF_24h", "ESR_Ohm_0h", "ESR_Ohm_24h",
        "LeakageCurrent_uA_0h", "LeakageCurrent_uA_24h", "Voltage_V_0h", "Voltage_V_24h",
    ),
}

MEASUREMENT_COLUMN_ALIASES = {
    "VGSth_V_0h": ("VGS_th_V_0h",),
    "VGSth_V_24h": ("VGS_th_V_24h",),
    "RDSon_mOhm_0h": ("RDS_on_mOhm_0h",),
    "RDSon_mOhm_24h": ("RDS_on_mOhm_24h",),
    "ForwardVoltage_V_0h": ("Forward_Voltage_V_0h",),
    "ForwardVoltage_V_24h": ("Forward_Voltage_V_24h",),
    "ForwardCurrent_mA_0h": ("Forward_Current_A_0h",),
    "ForwardCurrent_mA_24h": ("Forward_Current_A_24h",),
    "ReverseLeakage_uA_0h": ("Reverse_Leakage_Current_uA_0h",),
    "ReverseLeakage_uA_24h": ("Reverse_Leakage_Current_uA_24h",),
    "ReverseVoltage_V_0h": ("Reverse_Voltage_V_0h",),
    "ReverseVoltage_V_24h": ("Reverse_Voltage_V_24h",),
    "LeakageCurrent_uA_0h": ("Leakage_Current_mA_0h",),
    "LeakageCurrent_uA_24h": ("Leakage_Current_mA_24h",),
    "Voltage_V_0h": ("Voltage_V_Resistor_0h", "Voltage_V_Capacitor_0h"),
    "Voltage_V_24h": ("Voltage_V_Resistor_24h", "Voltage_V_Capacitor_24h"),
}

MEASUREMENT_ALIAS_MULTIPLIERS = {
    "forward_current_a_0h": 1000.0,
    "forward_current_a_24h": 1000.0,
    "leakage_current_ma_0h": 1000.0,
    "leakage_current_ma_24h": 1000.0,
}

_TYPE_ALIASES = {
    "mosfet": "mosfet", "mosfets": "mosfet",
    "resistor": "resistor", "resistors": "resistor",
    "diode": "diode", "diodes": "diode",
    "capacitor": "capacitor", "capacitors": "capacitor",
}
_ID_HEADERS = ("component_id", "part_id", "id")
_TYPE_HEADERS = ("component_type", "type", "component")
_LOT_HEADERS = ("lot_id", "lot", "batch_id", "batch")
MAX_ROWS = 5000


def normalize_component_type(value: str | None) -> str:
    normalized = (value or "").strip().lower()
    if normalized not in _TYPE_ALIASES:
        raise ValueError(f"Unsupported component type: {value or 'blank'}.")
    return _TYPE_ALIASES[normalized]


def parse_and_validate_csv(
    contents: bytes,
    *,
    mode: str,
    component_type: str | None = None,
    component_id: str | None = None,
    circuit_id: str | None = None,
    lot_id: str = "",
) -> list[ComponentRecord]:
    if mode not in {"single", "circuit", "lot"}:
        raise ValueError("Mode must be 'single', 'circuit', or 'lot'.")
    if not contents:
        raise ValueError("CSV file is empty.")
    try:
        text = contents.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ValueError("CSV must use UTF-8 encoding.") from error

    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    if not reader.fieldnames:
        raise ValueError("CSV must include a header row.")
    headers = [header.strip() if header else "" for header in reader.fieldnames]
    if any(not header for header in headers):
        raise ValueError("CSV headers cannot be blank.")
    if len({header.lower() for header in headers}) != len(headers):
        raise ValueError("CSV contains duplicate column names.")
    reader.fieldnames = headers
    header_lookup = {header.lower(): header for header in headers}

    def get_header(names: tuple[str, ...]) -> str | None:
        return next((header_lookup[name] for name in names if name in header_lookup), None)

    def get_measurement_header(column: str, row: dict[str, str]) -> str | None:
        names = (column, *MEASUREMENT_COLUMN_ALIASES.get(column, ()))
        for name in names:
            header = header_lookup.get(name.lower())
            if header is not None and str(row.get(header, "") or "").strip():
                return header
        return next(
            (header_lookup[name.lower()] for name in names if name.lower() in header_lookup),
            None,
        )

    id_header = get_header(_ID_HEADERS)
    type_header = get_header(_TYPE_HEADERS)
    lot_header = get_header(_LOT_HEADERS)
    if mode == "circuit" and not (circuit_id or "").strip():
        raise ValueError("Circuit ID is required in Full Circuit mode.")
    if mode == "circuit" and id_header is None:
        raise ValueError("Circuit CSV requires a component_id, part_id, or id column.")
    if mode == "circuit" and type_header is None:
        raise ValueError("Circuit CSV requires a component_type or type column.")
    if mode == "lot" and id_header is None:
        raise ValueError("Lot CSV requires a component_id, part_id, or id column.")

    raw_rows: list[tuple[int, dict[str, str]]] = []
    try:
        for row_number, row in enumerate(reader, start=2):
            if None in row:
                raise ValueError(f"CSV row {row_number} has more values than the header.")
            if not any((value or "").strip() for value in row.values()):
                continue
            if len(raw_rows) >= MAX_ROWS:
                raise ValueError(f"CSV cannot contain more than {MAX_ROWS} components.")
            raw_rows.append((row_number, row))
    except csv.Error as error:
        raise ValueError(f"CSV format is invalid: {error}") from error
    if not raw_rows:
        raise ValueError("CSV contains no component records.")
    if mode == "single" and len(raw_rows) != 1:
        raise ValueError("Single Component mode requires exactly one data row.")

    selected_type = normalize_component_type(component_type) if mode in {"single", "lot"} else None
    seen_ids: set[str] = set()
    records: list[ComponentRecord] = []
    issues: list[str] = []
    for row_number, row in raw_rows:
        row_type = normalize_component_type(row.get(type_header, "") if type_header else "") if type_header else None
        resolved_type = selected_type or row_type
        if resolved_type is None:
            issues.append(f"CSV row {row_number} is missing a component type.")
            continue
        if mode == "lot" and row_type is not None and row_type != selected_type:
            issues.append(
                f"CSV row {row_number} has type '{row_type}', which does not match the selected "
                f"lot component type '{selected_type}'."
            )
        resolved_id = (
            (component_id or "").strip()
            if mode == "single"
            else str(row.get(id_header, "") or "").strip()
        )
        if not resolved_id:
            issues.append(f"CSV row {row_number} is missing a component ID.")
        elif mode in {"circuit", "lot"} and resolved_id in seen_ids:
            issues.append(f"Duplicate component ID '{resolved_id}'.")
        seen_ids.add(resolved_id)

        resolved_lot = str(row.get(lot_header, "") or "").strip() or lot_id.strip()
        if mode == "lot" and not resolved_lot:
            issues.append(f"CSV row {row_number} is missing a Lot_ID; provide it in the CSV or Lot / Batch ID field.")
        measurements: dict[str, float] = {}
        for column in COMPONENT_SCHEMAS[resolved_type]:
            source_column = get_measurement_header(column, row)
            raw_value = row.get(source_column, "") if source_column else ""
            try:
                value = float(raw_value)
            except (TypeError, ValueError):
                issues.append(f"CSV row {row_number} is missing or has an invalid value for {column}.")
                continue
            if not math.isfinite(value):
                issues.append(f"CSV row {row_number} has a non-finite value for {column}.")
                continue
            if source_column != column:
                value *= MEASUREMENT_ALIAS_MULTIPLIERS.get(source_column.lower(), 1.0)
            measurements[column] = value

        records.append(ComponentRecord(
            component_id=resolved_id,
            component_type=resolved_type,
            lot_id=resolved_lot,
            measurements=measurements,
            source_row=row_number,
        ))

    if issues:
        raise ValueError(" ".join(issues))
    if mode in {"circuit", "lot"}:
        repeated = [component_id for component_id, count in Counter(r.component_id for r in records).items() if count > 1]
        if repeated:
            raise ValueError(f"Duplicate component IDs: {', '.join(repeated)}.")
    return records
