"""Optional public hospital coordinates; incident presets await verified locations."""
from config import settings

INCIDENT_PRESETS = []


def hospital():
    if settings.hospital_lat is None or settings.hospital_lng is None:
        return None
    return {"name": settings.hospital_name or "Hospital", "lat": settings.hospital_lat,
            "lng": settings.hospital_lng}
