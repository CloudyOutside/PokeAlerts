"""
scoring.py — Per-store signal scoring and state-change detection.

Scoring table
─────────────
  +3   Currently inside the morning restock time window
  +2   RedSky API reports in-store pickup availability at this store
  +3   State change: store went from no-stock → in-stock since last run

Alert thresholds (per store)
────────────────────────────
  2–3  🟢 Low confidence
  4–5  🟡 Medium confidence
  6+   🔴 High confidence

State is persisted to previous_state.json so Signal 3 actually fires
when availability flips between runs. GitHub Actions caches this file
via actions/cache across workflow runs.
"""

import json
import os

STATE_FILE = "previous_state.json"

# Alert level definitions: (min_score, emoji, label, color_int)
ALERT_LEVELS = [
    (6, "🔴", "HIGH",   0xED4245),  # Discord red
    (4, "🟡", "MEDIUM", 0xFEE75C),  # Discord yellow
    (2, "🟢", "LOW",    0x57F287),  # Discord green
]


# ---------------------------------------------------------------------------
# State persistence helpers
# ---------------------------------------------------------------------------

def _load_state() -> dict:
    """Load previous run state from disk. Returns empty dict if missing/corrupt."""
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            pass
    return {}


def _save_state(state: dict) -> None:
    """Persist current run state to disk for the next run."""
    try:
        with open(STATE_FILE, "w") as f:
            json.dump(state, f, indent=2)
    except OSError as exc:
        print(f"[scoring] Warning: could not save state: {exc}")


# ---------------------------------------------------------------------------
# Signal 3: Per-store state-change detection
# ---------------------------------------------------------------------------

def check_state_change(store_id: str, current_score: int, state: dict) -> dict:
    """
    Compare current RedSky score for a store against the previous run.
    Transition 0 → >0 = newly in-stock = +3.

    `state` is the loaded previous_state dict (shared across all stores in
    one run so we only read/write the file once per execution).
    """
    key = f"store_{store_id}_redsky_score"
    prev_score = state.get(key, 0)

    if prev_score == 0 and current_score > 0:
        return {
            "signal": f"state_change_{store_id}",
            "score": 3,
            "detail": "Stock changed from undetected → in-stock since last run (new restock).",
        }
    return {
        "signal": f"state_change_{store_id}",
        "score": 0,
        "detail": "No state change vs. previous run.",
    }


def build_new_state(per_store_signals: list[dict], old_state: dict) -> dict:
    """
    Build the state dict to persist for next run.
    Carries forward all existing keys and updates RedSky scores for each store.
    """
    new_state = dict(old_state)
    for sig in per_store_signals:
        store_id = sig.get("store_id")
        if store_id:
            new_state[f"store_{store_id}_redsky_score"] = sig["score"]
    return new_state


# ---------------------------------------------------------------------------
# Score aggregation (per store)
# ---------------------------------------------------------------------------

def compute_store_score(
    shared_signals: list[dict],
    store_signal: dict,
    state_signal: dict,
) -> tuple[int, list[str]]:
    """
    Aggregate all signals for one store into a total score + reasons list.
    shared_signals applies to every store (e.g. time_window).
    """
    all_signals = shared_signals + [store_signal, state_signal]
    total = 0
    reasons = []
    for s in all_signals:
        total += s["score"]
        if s["score"] > 0:
            reasons.append(f"[{s['signal']}] {s['detail']}")
    return total, reasons


def get_alert_level(score: int) -> dict | None:
    """Return alert level dict or None if score is below threshold."""
    for min_score, emoji, label, color in ALERT_LEVELS:
        if score >= min_score:
            return {"emoji": emoji, "label": label, "color": color}
    return None
