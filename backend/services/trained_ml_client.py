import json
import os
from collections.abc import Mapping
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from typing import Any

from fastapi import HTTPException


DEFAULT_ML_SERVICE_URL = "http://127.0.0.1:8001/screen-component"


def screen_component(
    *,
    component_type: str,
    measurements: dict[str, float],
    value_0h: float,
    value_24h: float,
) -> dict[str, Any]:
    payload = json.dumps({
        "component_type": component_type.upper(),
        "measurements": measurements,
        "value_0h": value_0h,
        "value_24h": value_24h,
    }).encode("utf-8")
    request = Request(
        os.environ.get("VYOMIX_ML_SERVICE_URL", DEFAULT_ML_SERVICE_URL),
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urlopen(request, timeout=30) as response:
            body = response.read()
    except HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise HTTPException(
            status_code=502,
            detail=f"Trained ML service returned HTTP {error.code}: {detail}",
        ) from error
    except (URLError, TimeoutError) as error:
        raise HTTPException(
            status_code=503,
            detail=f"Trained ML service is unavailable: {error}",
        ) from error

    try:
        data = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise HTTPException(
            status_code=502,
            detail="Trained ML service returned invalid JSON.",
        ) from error

    result = data.get("result") if isinstance(data, Mapping) else None
    if not isinstance(data, Mapping) or not data.get("success") or not isinstance(result, Mapping):
        raise HTTPException(
            status_code=502,
            detail="Trained ML service returned an invalid screening response.",
        )
    return dict(result)
