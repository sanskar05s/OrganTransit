import asyncio
import csv
from datetime import datetime, timezone
from io import StringIO
import re

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from deps import get_current_user, require_doctor_for_transport
from rules import evaluate
from supabase_client import supabase

router = APIRouter(prefix="/transports", tags=["export"])
PAGE_SIZE = 1000
HEADERS = [
    "Timestamp", "Temperature(C)", "Humidity(%)", "AccX(g)", "AccY(g)", "AccZ(g)",
    "Angle(deg)", "Latitude", "Longitude", "LDR", "Alert", "PeakG(g)", "Speed(km/h)",
]


def _safe_cell(value):
    if value is None:
        return ""
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def _timestamp_utc(value):
    if isinstance(value, datetime):
        parsed = value
    else:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _read_page(transport_id: str, start: int):
    result = (supabase.table("sensor_readings").select("*")
              .eq("transport_id", transport_id)
              .order("ts").order("id")
              .range(start, start + PAGE_SIZE - 1).execute())
    return result.data or []


def _csv_row(writer, reading: dict, temp_mode: str):
    alert_types = [alert_type for alert_type, _message in evaluate(reading, temp_mode)]
    cells = [
        _timestamp_utc(reading["ts"]), reading.get("temp"), reading.get("hum"),
        reading.get("ax"), reading.get("ay"), reading.get("az"), reading.get("tilt"),
        reading.get("lat"), reading.get("lng"), reading.get("ldr"), "; ".join(alert_types),
        reading.get("peak_g"), reading.get("speed_kmh"),
    ]
    writer.writerow([_safe_cell(cell) for cell in cells])


@router.get("/{transport_id}/export.csv")
async def export_csv(transport_id: str, user: dict = Depends(get_current_user)):
    try:
        await require_doctor_for_transport(transport_id, user)
    except HTTPException as exc:
        if exc.status_code in {403, 404}:
            raise HTTPException(status_code=404, detail="transport not found") from None
        raise

    transport_result = await asyncio.to_thread(
        lambda: supabase.table("transports").select("transport_code, temp_mode")
        .eq("id", transport_id).execute()
    )
    if not transport_result.data:
        raise HTTPException(status_code=404, detail="transport not found")
    transport = transport_result.data[0]
    first_page = await asyncio.to_thread(_read_page, transport_id, 0)

    code = transport.get("transport_code") or transport_id
    safe_code = re.sub(r"[^A-Za-z0-9_-]", "", str(code)) or "transport"
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H-%M")
    filename = f"organ_data_{safe_code}_{stamp}.csv"

    def stream_rows():
        buffer = StringIO(newline="")
        writer = csv.writer(buffer, lineterminator="\r\n")
        writer.writerow(HEADERS)
        yield buffer.getvalue()
        buffer.seek(0)
        buffer.truncate(0)

        offset = 0
        page = first_page
        while page:
            for reading in page:
                _csv_row(writer, reading, transport.get("temp_mode") or "cold")
                yield buffer.getvalue()
                buffer.seek(0)
                buffer.truncate(0)
            if len(page) < PAGE_SIZE:
                break
            offset += PAGE_SIZE
            page = _read_page(transport_id, offset)

    return StreamingResponse(
        stream_rows(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-CSV-Has-Data": "true" if first_page else "false",
        },
    )
