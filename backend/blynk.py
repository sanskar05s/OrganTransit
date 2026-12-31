import math

import httpx

BLYNK_BASE = "https://blynk.cloud/external/api"


async def blynk_get(token: str, pin: str) -> float | None:
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            r = await client.get(f"{BLYNK_BASE}/get", params={"token": token, "pin": pin})
            r.raise_for_status()
            return float(r.text)
    except Exception:
        return None


async def blynk_set(token: str, pin: str, value) -> bool:
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            r = await client.get(f"{BLYNK_BASE}/update", params={"token": token, "pin": pin, "value": value})
            r.raise_for_status()
            return True
    except Exception:
        return False


async def blynk_get_all(token: str, pins: dict) -> dict:
    """Fetch all configured datastreams with one getAll request.

    Missing, null, malformed and non-finite values become None. Never expose
    the request URL: Blynk's token is a query parameter.
    """
    keys = list(pins)
    empty = {key: None for key in keys}
    if not token:
        return empty
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            response = await client.get(f"{BLYNK_BASE}/getAll", params={"token": token})
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            return empty
        values = {}
        for key, pin in pins.items():
            raw = payload.get(str(pin).lower())
            if isinstance(raw, bool) or raw is None:
                values[key] = None
                continue
            try:
                number = float(raw)
            except (TypeError, ValueError):
                values[key] = None
                continue
            if not math.isfinite(number):
                values[key] = None
            elif key == "gps_valid":
                values[key] = bool(int(number)) if number in (0, 1) else None
            elif key in {"ldr", "dev_status", "fw_version", "upload_seq"}:
                values[key] = int(number) if number.is_integer() else None
            else:
                values[key] = number
        return values
    except Exception:
        return empty
