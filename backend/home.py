"""Doctor's cross-module counts; no patient data is exposed here."""
from fastapi import APIRouter, Depends

import ambulance_db as db
from deps import require_doctor

router = APIRouter(tags=["home"], dependencies=[Depends(require_doctor)])
LEVEL_ORDER = {"low": 0, "low_medium": 1, "medium": 2, "high": 3}


@router.get("/home/summary")
def summary():
    organ_rows = list(db.pages(db.supabase.table("transports").select("status")
                          .in_("status", ("pending", "active"))))
    trips = list(db.pages(db.supabase.table("ambulance_trips").select("id,status")
                          .in_("status", ("pending", "active", "paused", "arrived"))))
    open_ids = [row["id"] for row in trips]
    latest = (list(db.pages(db.supabase.table("ambulance_latest").select("trip_id,level")
                            .in_("trip_id", open_ids))) if open_ids else [])
    open_alerts = (list(db.pages(db.supabase.table("ambulance_alerts").select("id")
                                 .in_("trip_id", open_ids).eq("resolved", False))) if open_ids else [])
    levels = [row["level"] for row in latest if row.get("level") in LEVEL_ORDER]
    return {"organ": {state: sum(row["status"] == state for row in organ_rows)
                      for state in ("pending", "active")},
            "ambulance": {**{state: sum(row["status"] == state for row in trips)
                             for state in ("pending", "active", "paused", "arrived")},
                          "open_alerts": len(open_alerts),
                          "highest_level": max(levels, key=LEVEL_ORDER.get) if levels else None}}
