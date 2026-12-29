"""Compatibility helpers for worker polling and existing callers."""
import asyncio
from datetime import datetime, timezone
import logging

from rules import evaluate
from events import ALERT_OPENED, ALERT_RESOLVED, log_event
from supabase_client import supabase

DEFAULT_PINS = {
    "temp": "V0", "hum": "V1", "ax": "V2", "ay": "V3", "az": "V4",
    "lat": "V5", "lng": "V6", "ldr": "V7", "tilt": "V10",
}
READING_KEYS = ("temp", "hum", "ax", "ay", "az", "tilt", "lat", "lng", "ldr")
SENSOR_PIN_KEYS = frozenset(READING_KEYS)
logger = logging.getLogger(__name__)


def resolve_pins(custom: dict | None) -> dict:
    safe_custom = custom if isinstance(custom, dict) else {}
    return {**DEFAULT_PINS, **{key: value for key, value in safe_custom.items() if key in SENSOR_PIN_KEYS}}


async def evaluate_alerts(transport_id: str, temp_mode: str, values: dict):
    checks = evaluate(values, temp_mode)
    active_types = {kind for kind, _ in checks}
    all_types = ("temperature", "acceleration", "tiltAngle", "boxStatus")
    for alert_type, message in checks:
        existing = (supabase.table("alerts").select("id").eq("transport_id", transport_id)
                    .eq("type", alert_type).eq("resolved", False).execute())
        if not existing.data:
            supabase.table("alerts").insert(
                {"transport_id": transport_id, "type": alert_type, "message": message}
            ).execute()
            await asyncio.to_thread(log_event, transport_id, ALERT_OPENED, None, {"alert_type": alert_type})
    for alert_type in all_types:
        if alert_type not in active_types:
            existing = (supabase.table("alerts").select("id").eq("transport_id", transport_id)
                        .eq("type", alert_type).eq("resolved", False).execute())
            supabase.table("alerts").update(
                {"resolved": True, "resolved_at": datetime.now(timezone.utc).isoformat()}
            ).eq("transport_id", transport_id).eq("type", alert_type).eq("resolved", False).execute()
            for _alert in existing.data or []:
                await asyncio.to_thread(log_event, transport_id, ALERT_RESOLVED, None, {"alert_type": alert_type})


async def poll_once():
    from worker import process_transport
    rows = supabase.table("transports").select("*").eq("status", "active").eq("system_active", True).execute()
    for transport in rows.data or []:
        try:
            await process_transport(transport)
        except Exception as exc:
            logger.warning("Poll failed for transport %s (%s)", transport.get("id", "unknown"), type(exc).__name__)


async def poller_loop():
    import asyncio
    while True:
        await poll_once()
        await asyncio.sleep(3)
