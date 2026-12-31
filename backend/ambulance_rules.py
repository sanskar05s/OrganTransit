"""Pure alert transitions for simulated NEWS2 observations."""
from dataclasses import asdict

from news2 import score

SEVERITIES = ("attention", "urgent", "critical")


def evaluate(result, open_alerts, vitals=None):
    desired = {}
    if result.level in ("medium", "high"):
        desired["news2_level"] = ("critical" if result.level == "high" else "urgent",
                                  f"NEWS2 {result.total} ({result.level})")
    for part in result.red_params:
        field = {"pulse": "hr", "temp": "temp_c"}.get(part, part)
        key = "red_" + ("hr" if part == "pulse" else part)
        value = (vitals or {}).get(field, "--")
        desired[key] = ("attention", f"{field} {value} scored 3 (NEWS2 {result.total})")

    actions = []
    previous = {a["alert_key"]: a for a in open_alerts}
    for key, (severity, message) in desired.items():
        old = previous.pop(key, None)
        if not old:
            action = "open"
        elif old["severity"] != severity:
            action = "escalate"
        elif old.get("payload", {}).get("good"):
            action = "reset"
        else:
            continue
        actions.append(dict(action=action, alert_key=key, severity=severity, message=message))
    for key, old in previous.items():
        part = key.removeprefix("red_")
        if key == "news2_level":
            valid = result.complete
        else:
            valid = result.parts.get("pulse" if part == "hr" else part) is not None
        good = old.get("payload", {}).get("good", 0)
        if valid or good:
            actions.append(dict(action=("resolve" if good else "count") if valid else "reset",
                                alert_key=key, severity=old["severity"], message=old["message"]))
    return actions


def preview(vitals):
    result = score(vitals)
    return {"simulated": True, "news2": asdict(result), "alerts": evaluate(result, [], vitals)}
