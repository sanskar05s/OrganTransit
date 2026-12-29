from datetime import datetime, timedelta, timezone

import pytest

from routing import (
    calculate_eta,
    haversine_m,
    point_along_polyline,
    project_point_on_polyline,
    remaining_m,
)


ROUTE = [(19.0, 72.0), (19.0, 72.01), (19.0, 72.02)]


def test_projection_at_start_inside_segment_and_past_end():
    start, along, off_route = project_point_on_polyline(ROUTE[0], ROUTE)
    assert start == pytest.approx(ROUTE[0])
    assert along == pytest.approx(0)
    assert off_route == pytest.approx(0)

    snapped, along, off_route = project_point_on_polyline((19.0001, 72.015), ROUTE)
    assert snapped == pytest.approx((19.0, 72.015))
    assert along == pytest.approx(haversine_m(ROUTE[0], (19.0, 72.015)), rel=0.001)
    assert 10 < off_route < 12

    snapped, along, off_route = project_point_on_polyline((19.0, 72.03), ROUTE)
    assert snapped == pytest.approx(ROUTE[-1])
    assert along == pytest.approx(sum(haversine_m(a, b) for a, b in zip(ROUTE, ROUTE[1:])))
    assert off_route > 1000


def test_remaining_distance_and_point_along_route():
    total = sum(haversine_m(a, b) for a, b in zip(ROUTE, ROUTE[1:]))
    assert remaining_m(ROUTE, total / 2) == pytest.approx(total / 2)
    assert remaining_m(ROUTE, total + 100) == 0
    assert point_along_polyline(ROUTE, total / 2) == pytest.approx((19.0, 72.01))
    assert point_along_polyline(ROUTE, total * 2) == pytest.approx(ROUTE[-1])


def test_eta_states_no_route_no_gps_arrived_and_off_route():
    now = datetime(2026, 12, 29, 12, tzinfo=timezone.utc)
    route = {"geometry": ROUTE, "distance_m": 1000, "duration_s": 180}
    assert calculate_eta(None, [], now)["status"] == "no_route"
    assert calculate_eta(route, [{"ts": now.isoformat(), "lat": 0, "lng": 0}], now)["status"] == "no_gps"

    arrived = calculate_eta(route, [{"ts": now.isoformat(), "lat": 19.0, "lng": 72.02}], now)
    assert arrived["status"] == "arrived" and arrived["eta_seconds"] == 0

    off_route = calculate_eta(route, [{"ts": now.isoformat(), "lat": 19.01, "lng": 72.01}], now)
    assert off_route["status"] == "off_route"
    assert off_route["off_route_m"] > 150


def test_eta_speed_uses_recent_points_and_falls_back_to_route_average():
    now = datetime(2026, 12, 29, 12, tzinfo=timezone.utc)
    route = {"geometry": ROUTE, "distance_m": 2000, "duration_s": 360}
    points = [
        {"ts": (now - timedelta(seconds=60)).isoformat(), "lat": 19.0, "lng": 72.005},
        {"ts": (now - timedelta(seconds=30)).isoformat(), "lat": 19.0, "lng": 72.006},
        {"ts": now.isoformat(), "lat": 19.0, "lng": 72.007},
    ]
    recent = calculate_eta(route, points, now)
    assert recent["status"] == "ok"
    assert recent["basis"] == "recent_speed"
    assert recent["speed_kmh_used"] >= 10

    fallback = calculate_eta(route, points[-1:], now)
    assert fallback["basis"] == "route_average"
    assert fallback["speed_kmh_used"] == pytest.approx(20)


def test_eta_ignores_speed_jumps_over_200_kmh():
    now = datetime(2026, 12, 29, 12, tzinfo=timezone.utc)
    route = {"geometry": ROUTE, "distance_m": 2000, "duration_s": 360}
    points = [
        {"ts": (now - timedelta(seconds=60)).isoformat(), "lat": 19.0, "lng": 72.005},
        {"ts": (now - timedelta(seconds=30)).isoformat(), "lat": 19.0, "lng": 72.04},
        {"ts": now.isoformat(), "lat": 19.0, "lng": 72.007},
    ]
    result = calculate_eta(route, points, now)
    assert result["basis"] == "route_average"

