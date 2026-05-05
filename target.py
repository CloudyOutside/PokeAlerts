"""
target.py — Target restock signal detection

Two signals per store:
  Signal 1: Time-of-day window (+3) — are we in the 7–11 AM restock window?
  Signal 2: RedSky fulfillment API (+2) — does Target's own API report
             in-store pickup availability for Pokémon cards at this store?

Stores checked (zip 08820 area):
  • Target Edison/Menlo Park  — store_id 1357, zip 08837
  • Target South Plainfield   — store_id 2459, zip 07080

TCINs are Target's internal product IDs for popular Pokémon card products.
We check a small curated list covering booster packs and ETBs.
"""

import datetime
import requests

# ---------------------------------------------------------------------------
# Your local Target stores
# ---------------------------------------------------------------------------
# store_id is Target's numeric store identifier (visible in Target URLs /
# source when you browse a product page while your store is set).
STORES = [
    {
        "name": "Target Edison (Menlo Park)",
        "store_id": "1357",
        "zip": "08837",
        "state": "NJ",
        "lat": "40.5517",
        "lon": "-74.3326",
    },
    {
        "name": "Target South Plainfield",
        "store_id": "2459",
        "zip": "07080",
        "state": "NJ",
        "lat": "40.5482",
        "lon": "-74.4265",
    },
]

# ---------------------------------------------------------------------------
# Pokémon card TCINs to monitor
# Keep this list short — each TCIN adds one API call.
# ---------------------------------------------------------------------------
POKEMON_TCINS = [
    "14840186",   # Pokémon TCG: Scarlet & Violet Booster Pack
    "87959842",   # Pokémon TCG: Paldea Evolved Booster Bundle
    "91748555",   # Pokémon TCG: Obsidian Flames Elite Trainer Box
    "54581536",   # Pokémon TCG: 151 Booster Bundle
    "89946489",   # Pokémon TCG: Paradox Rift Booster Bundle
]

# RedSky API endpoint — publicly accessible, no login required.
REDSKY_URL = "https://redsky.target.com/redsky_aggregations/v1/web/pdp_fulfillment_v1"
REDSKY_KEY = "ff457966e64d5e877fdbad070f276d18ecec4a01"

# Restock time window (Eastern time, UTC-4 approximation)
RESTOCK_WINDOW_START = datetime.time(7, 0)
RESTOCK_WINDOW_END   = datetime.time(11, 0)

REQUEST_TIMEOUT = 12

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0 Safari/537.36"
    ),
    "Accept": "application/json",
    "Referer": "https://www.target.com/",
}


# ---------------------------------------------------------------------------
# Signal 1: Time-of-day window (shared, evaluated once)
# ---------------------------------------------------------------------------

def check_time_window() -> dict:
    eastern = datetime.timezone(datetime.timedelta(hours=-4))
    now_et = datetime.datetime.now(tz=eastern).time()
    in_window = RESTOCK_WINDOW_START <= now_et <= RESTOCK_WINDOW_END
    return {
        "signal": "time_window",
        "score": 3 if in_window else 0,
        "detail": (
            f"Eastern time {now_et.strftime('%H:%M')} is within the "
            f"{RESTOCK_WINDOW_START.strftime('%H:%M')}–{RESTOCK_WINDOW_END.strftime('%H:%M')} restock window."
            if in_window
            else f"Outside restock window (Eastern time: {now_et.strftime('%H:%M')})."
        ),
    }


# ---------------------------------------------------------------------------
# Signal 2: RedSky per-store fulfillment check
# ---------------------------------------------------------------------------

def _query_redsky(tcin: str, store: dict) -> dict | None:
    """
    Query Target's RedSky fulfillment API for one TCIN at one store.
    Returns the parsed JSON response or None on error.
    """
    params = {
        "key": REDSKY_KEY,
        "tcin": tcin,
        "store_id": store["store_id"],
        "store_positions_store_id": store["store_id"],
        "has_store_positions_store_id": "true",
        "zip": store["zip"],
        "state": store["state"],
        "latitude": store["lat"],
        "longitude": store["lon"],
        "pricing_store_id": store["store_id"],
        "has_pricing_store_id": "true",
        "is_bot": "false",
    }
    try:
        resp = requests.get(
            REDSKY_URL,
            params=params,
            headers=HEADERS,
            timeout=REQUEST_TIMEOUT,
        )
        resp.raise_for_status()
        return resp.json()
    except Exception:
        return None


def _parse_in_store_availability(data: dict) -> tuple[bool, str]:
    """
    Walk the RedSky fulfillment response looking for in-store pickup signals.
    Returns (is_available: bool, reason: str).

    RedSky response path (simplified):
      data.product.fulfillment.store_options[].location_available_to_promise_quantity
      data.product.fulfillment.store_options[].order_pickup.availability_status
        → "IN_STOCK" | "OUT_OF_STOCK" | "LIMITED_STOCK" | "UNAVAILABLE"
    """
    try:
        fulfillment = data["data"]["product"]["fulfillment"]
        store_options = fulfillment.get("store_options", [])
        if not store_options:
            return False, "No store_options in fulfillment response."

        option = store_options[0]

        # Check order pickup status
        pickup = option.get("order_pickup", {})
        status = pickup.get("availability_status", "").upper()

        # Check on-hand quantity
        qty = option.get("location_available_to_promise_quantity", 0)
        try:
            qty = float(qty)
        except (TypeError, ValueError):
            qty = 0

        available_statuses = {"IN_STOCK", "LIMITED_STOCK", "AVAILABLE"}
        if status in available_statuses or qty > 0:
            return True, f"pickup_status={status!r} qty={qty}"
        return False, f"pickup_status={status!r} qty={qty}"

    except (KeyError, IndexError, TypeError):
        return False, "Could not parse fulfillment response."


def check_store_availability(store: dict) -> dict:
    """
    Check all monitored TCINs for a given store.
    Returns a signal result dict with score 0 or +2.
    """
    hits = []
    for tcin in POKEMON_TCINS:
        data = _query_redsky(tcin, store)
        if data is None:
            continue
        available, reason = _parse_in_store_availability(data)
        if available:
            hits.append(f"TCIN {tcin}: {reason}")

    if hits:
        return {
            "signal": f"redsky_{store['store_id']}",
            "score": 2,
            "detail": f"{store['name']} — In-stock: {'; '.join(hits)}",
            "store": store["name"],
            "store_id": store["store_id"],
        }
    return {
        "signal": f"redsky_{store['store_id']}",
        "score": 0,
        "detail": f"{store['name']} — No in-stock Pokémon TCINs found.",
        "store": store["name"],
        "store_id": store["store_id"],
    }


# ---------------------------------------------------------------------------
# Public interface
# ---------------------------------------------------------------------------

def run_checks() -> tuple[list[dict], list[dict]]:
    """
    Run all signals.
    Returns:
      (shared_signals, per_store_signals)

    shared_signals    — time window (applies to all stores)
    per_store_signals — one RedSky result dict per store
    """
    shared = [check_time_window()]
    per_store = [check_store_availability(s) for s in STORES]
    return shared, per_store
