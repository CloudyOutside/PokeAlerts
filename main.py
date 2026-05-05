"""
main.py — Entry point for the Target Pokémon card restock detector.

Per-store orchestration flow (runs once per store per execution):
  1. Run shared signals (time window)           target.py
  2. Run per-store RedSky signals               target.py
  3. Load previous state from disk              scoring.py
  4. Compute per-store state-change signal      scoring.py
  5. Aggregate per-store score                  scoring.py
  6. Determine alert level                      scoring.py
  7. Dedup guard — skip if same level sent
     within DEDUP_WINDOW_MINUTES for this store this file
  8. Send Discord embed                         alerts.py
  9. Write to JSON log                          logger.py
 10. Save updated state for next run            scoring.py
"""

import datetime
import json
import os
import sys

import target
import scoring
import alerts
import logger

# ---------------------------------------------------------------------------
# Deduplication: per-store, suppress repeat alerts within this window
# ---------------------------------------------------------------------------
DEDUP_WINDOW_MINUTES = 30
DEDUP_FILE = "last_alert_state.json"


def _load_dedup() -> dict:
    if os.path.exists(DEDUP_FILE):
        try:
            with open(DEDUP_FILE, "r") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            pass
    return {}


def _save_dedup(dedup: dict) -> None:
    try:
        with open(DEDUP_FILE, "w") as f:
            json.dump(dedup, f, indent=2)
    except OSError as exc:
        print(f"[main] Could not save dedup state: {exc}")


def _is_duplicate(dedup: dict, store_id: str, level: str) -> bool:
    """True if the same alert level was sent for this store within the window."""
    key = f"store_{store_id}"
    last = dedup.get(key, {})
    if last.get("level") != level:
        return False
    try:
        sent_at = datetime.datetime.fromisoformat(last["sent_at"].replace("Z", "+00:00"))
        age = datetime.datetime.now(datetime.timezone.utc) - sent_at
        return age.total_seconds() < DEDUP_WINDOW_MINUTES * 60
    except (KeyError, ValueError):
        return False


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    print("[main] Starting Target Pokémon restock check…")

    # 1–2. Run all signals
    shared_signals, per_store_signals = target.run_checks()
    time_score = shared_signals[0]["score"]
    print(f"[main] Time window score: {time_score}")
    for s in per_store_signals:
        print(f"[main] {s['store']} RedSky score: {s['score']} — {s['detail']}")

    # 3. Load persisted state (read once, update all stores, write once)
    state = scoring._load_state()
    dedup = _load_dedup()

    alerted_any = False

    for store_sig in per_store_signals:
        store_id   = store_sig["store_id"]
        store_name = store_sig["store"]

        # 4. State-change signal for this store
        state_sig = scoring.check_state_change(
            store_id=store_id,
            current_score=store_sig["score"],
            state=state,
        )

        # 5. Aggregate score
        total, reasons = scoring.compute_store_score(
            shared_signals=shared_signals,
            store_signal=store_sig,
            state_signal=state_sig,
        )
        print(f"[main] {store_name} total score: {total} | reasons: {reasons}")

        # 6. Alert level
        alert_level = scoring.get_alert_level(total)
        if alert_level is None:
            print(f"[main] {store_name} — score {total} below threshold, no alert.")
            logger.log_no_alert(store_name, total, shared_signals + [store_sig, state_sig])
            continue

        # 7. Dedup guard
        if _is_duplicate(dedup, store_id, alert_level["label"]):
            print(
                f"[main] {store_name} — duplicate {alert_level['label']} alert "
                f"suppressed (sent within {DEDUP_WINDOW_MINUTES} min)."
            )
            continue

        # 8. Send Discord alert
        print(f"[main] {store_name} — {alert_level['emoji']} {alert_level['label']} alert, sending…")
        sent = alerts.send_discord_alert(
            store=store_name,
            score=total,
            alert=alert_level,
            reasons=reasons,
        )

        # 9. Log
        logger.log_alert(
            store=store_name,
            score=total,
            alert=alert_level,
            reasons=reasons,
            message_sent=sent,
        )

        # Update dedup if Discord send succeeded
        if sent:
            dedup[f"store_{store_id}"] = {
                "level": alert_level["label"],
                "sent_at": datetime.datetime.utcnow().isoformat() + "Z",
            }
            alerted_any = True

    # 10. Persist updated state and dedup
    new_state = scoring.build_new_state(per_store_signals, state)
    scoring._save_state(new_state)
    _save_dedup(dedup)

    print("[main] Done.")


if __name__ == "__main__":
    main()
