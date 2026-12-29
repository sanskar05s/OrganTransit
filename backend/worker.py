"""Standalone sensor worker: python worker.py"""
import asyncio
import logging
import os
import socket
import time
import uuid

from poller import READING_KEYS, evaluate_alerts
from events import DEVICE_OFFLINE, DEVICE_ONLINE, log_event
from sources import make_source
from supabase_client import supabase

logger = logging.getLogger(__name__)
FAILURE_THRESHOLD = 3


def _set_device_state(transport_id: str, online: bool, error: str | None):
    current = (supabase.table("transports").select("device_online, last_error")
               .eq("id", transport_id).execute())
    if not current.data:
        return
    row = current.data[0]
    if row.get("device_online") is online and row.get("last_error") == error:
        return
    supabase.table("transports").update({"device_online": online, "last_error": error}).eq("id", transport_id).execute()
    if row.get("device_online") is not online:
        log_event(transport_id, DEVICE_ONLINE if online else DEVICE_OFFLINE)


async def process_transport(transport: dict, failure_counts: dict | None = None):
    failure_counts = failure_counts if failure_counts is not None else {}
    transport_id = transport["id"]
    secrets_result = (supabase.table("transport_secrets").select("blynk_auth_token, blynk_pin_map")
                      .eq("transport_id", transport_id).execute())
    secret_row = secrets_result.data[0] if secrets_result.data else None
    source = make_source(transport, secret_row)
    result = await source.read() if hasattr(source.read, "__call__") and asyncio.iscoroutinefunction(source.read) else source.read()
    if not result.ok:
        count = failure_counts.get(transport_id, 0) + 1
        failure_counts[transport_id] = count
        if count >= FAILURE_THRESHOLD:
            _set_device_state(transport_id, False, result.error or "device read failed")
        return False

    failure_counts.pop(transport_id, 0)
    values = result.values
    box_status = "OPEN" if values.get("ldr") is not None and values["ldr"] < 2000 else (
        "CLOSED" if values.get("ldr") is not None else None
    )
    try:
        supabase.table("sensor_readings").insert({
            "transport_id": transport_id,
            **{key: values.get(key) for key in READING_KEYS},
            "box_status": box_status,
        }).execute()
    except Exception as exc:
        if "terminal transport" in str(exc).lower():
            return False
        raise
    await evaluate_alerts(transport_id, transport.get("temp_mode", "cold"), values)
    _set_device_state(transport_id, True, None)
    return True


async def process_transports(transports: list[dict], failure_counts: dict | None = None):
    for transport in transports:
        try:
            await process_transport(transport, failure_counts)
        except Exception as exc:
            logger.warning("Worker transport %s failed (%s)", transport.get("id", "unknown"), type(exc).__name__)


def acquire_lease(holder: str) -> bool:
    result = supabase.rpc("acquire_worker_lease", {
        "p_name": "poller", "p_holder": holder, "p_ttl_seconds": 15,
    }).execute()
    data = result.data
    if isinstance(data, bool):
        return data
    if isinstance(data, list) and data:
        return bool(data[0])
    return bool(data)


async def worker_loop():
    holder = f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    failure_counts = {}
    while True:
        try:
            if acquire_lease(holder):
                rows = (supabase.table("transports").select("*").eq("status", "active")
                        .eq("system_active", True).execute())
                await process_transports(rows.data or [], failure_counts)
        except Exception as exc:
            logger.warning("Worker iteration failed (%s)", type(exc).__name__)
        await asyncio.sleep(3)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(worker_loop())
