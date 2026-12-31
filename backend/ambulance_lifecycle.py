"""Legal changes to a simulated ambulance trip."""
OPEN = ("pending", "active", "paused", "arrived")
ACTIONS = {
    "start": ("pending", "active"), "pause": ("active", "paused"),
    "resume": ("paused", "active"), "arrive": ("active", "arrived"),
    "complete": ("arrived", "completed"),
}
RESETTABLE = ("pending", "active", "paused")


def can_transition(old, new):
    return (old, new) in ACTIONS.values() or (old in RESETTABLE and new == "aborted")
