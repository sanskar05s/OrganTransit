"""Pure transport status transition rules shared by routes and tests."""

from fastapi import HTTPException

TRANSITIONS = {
    "pending": frozenset({"active", "aborted"}),
    "active": frozenset({"completed", "aborted"}),
    "completed": frozenset(),
    "aborted": frozenset(),
}


def can_transition(old: str, new: str) -> bool:
    return new in TRANSITIONS.get(old, frozenset())


def raise_lifecycle_conflict(exc: Exception) -> None:
    message = str(exc).lower()
    if "terminal transports are read-only" in message or "illegal transport status transition" in message:
        raise HTTPException(status_code=409, detail="transport changed state; refresh and retry") from exc
