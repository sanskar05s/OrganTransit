"""Pure upload sequence handling shared by the hardware worker and tests."""


def classify_upload(previous: dict | None, sequence: int, now: float, stale_after: float):
    """Return (decision, missed_uploads, new_state, stale).

    Sequence numbers count device upload attempts, including failed attempts.
    A lower number means the board rebooted and restarted its counter.
    """
    if previous is None:
        return "baseline", 0, {"sequence": sequence, "last_seen": now}, False
    old_sequence = previous["sequence"]
    if sequence == old_sequence:
        stale = now - previous["last_seen"] > stale_after
        return "duplicate", 0, previous, stale
    if sequence < old_sequence:
        return "reboot", 0, {"sequence": sequence, "last_seen": now}, False
    return "accept", sequence - old_sequence - 1, {"sequence": sequence, "last_seen": now}, False
