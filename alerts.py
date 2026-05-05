"""
alerts.py — Discord webhook alerting via rich embeds.

Reads DISCORD_WEBHOOK_URL from the environment (set as a GitHub Secret).
Never hardcodes credentials.
"""

import datetime
import os
import requests

WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL", "")
REQUEST_TIMEOUT = 10


def _build_embed(
    store: str,
    score: int,
    alert: dict,
    reasons: list[str],
    now_iso: str,
    now_human: str,
) -> dict:
    """Construct a Discord embed payload dict."""
    reason_text = "\n".join(f"• {r}" for r in reasons) if reasons else "• Heuristic threshold met"

    description = (
        f"**Reason(s) triggered:**\n{reason_text}\n\n"
        f"**Confidence note:** This is a heuristic signal. "
        f"Restock likely occurred within the last **10–20 minutes**, "
        f"but detection is not guaranteed.\n\n"
        f"**Timestamp:** {now_human}\n"
        f"**ISO:** `{now_iso}`\n"
        f"**Score:** `{score}`"
    )

    return {
        "title": f"{alert['emoji']} Target Restock Alert — {alert['label']} confidence",
        "description": description,
        "color": alert["color"],
        "fields": [
            {"name": "Store", "value": store, "inline": True},
            {"name": "Alert Level", "value": f"{alert['emoji']} {alert['label']}", "inline": True},
        ],
        "footer": {
            "text": f"Detected at {now_human} • Runs every 10 min via GitHub Actions"
        },
    }


def send_discord_alert(
    store: str,
    score: int,
    alert: dict,
    reasons: list[str],
) -> bool:
    """
    Send a Discord embed to the configured webhook.
    Returns True on success, False on failure.
    """
    if not WEBHOOK_URL:
        print("[alerts] DISCORD_WEBHOOK_URL not set — skipping Discord notification.")
        return False

    now = datetime.datetime.utcnow()
    now_iso = now.isoformat() + "Z"
    now_human = now.strftime("%Y-%m-%d %H:%M UTC")

    embed = _build_embed(store, score, alert, reasons, now_iso, now_human)
    payload = {"embeds": [embed]}

    try:
        resp = requests.post(
            WEBHOOK_URL,
            json=payload,
            timeout=REQUEST_TIMEOUT,
        )
        resp.raise_for_status()
        print(f"[alerts] Discord alert sent — {alert['label']} confidence (score {score}).")
        return True
    except requests.exceptions.RequestException as exc:
        print(f"[alerts] Failed to send Discord alert: {exc}")
        return False
