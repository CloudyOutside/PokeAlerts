"""
logger.py — Append-only JSON alert log.

Each alert is written to alerts_log.json as a newline-delimited JSON entry
(JSON Lines format) for easy parsing and grepping.
"""

import datetime
import json
import os

LOG_FILE = "alerts_log.json"


def log_alert(
    store: str,
    score: int,
    alert: dict,
    reasons: list[str],
    message_sent: bool,
) -> None:
    """Append a structured alert entry to the JSON log file."""
    entry = {
        "timestamp": datetime.datetime.utcnow().isoformat() + "Z",
        "store": store,
        "score": score,
        "alert_level": alert["label"],
        "trigger_reasons": reasons,
        "message_sent": message_sent,
    }

    try:
        with open(LOG_FILE, "a") as f:
            f.write(json.dumps(entry) + "\n")
        print(f"[logger] Entry appended to {LOG_FILE}.")
    except OSError as exc:
        print(f"[logger] Failed to write log: {exc}")


def log_no_alert(store: str, score: int, signals: list[dict]) -> None:
    """Log a run that did not cross the alert threshold (for diagnostics)."""
    entry = {
        "timestamp": datetime.datetime.utcnow().isoformat() + "Z",
        "type": "no_alert",
        "store": store,
        "score": score,
        "signals": [{"signal": s["signal"], "score": s["score"]} for s in signals],
    }

    try:
        with open(LOG_FILE, "a") as f:
            f.write(json.dumps(entry) + "\n")
    except OSError:
        pass  # Non-critical; silently skip
