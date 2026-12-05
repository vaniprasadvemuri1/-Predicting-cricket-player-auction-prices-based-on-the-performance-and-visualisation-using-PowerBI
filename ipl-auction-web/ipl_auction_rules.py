"""
TATA IPL player auction rules (2025–27 mega-auction cycle).

Sources: IPLT20 player regulations, BCCI franchise circular on bid increments.
"""

from __future__ import annotations

PURSE_CR = 120.0
SQUAD_MAX = 25
SQUAD_MIN = 18
OVERSEAS_MAX = 8
LOT_TIMER_SEC = 10
AUTO_NEXT_SEC = 4
MIN_BASE_PRICE_CR = 0.30  # ₹30 Lakh minimum reserve (2025 mega auction)
MIN_SLOT_RESERVE_CR = 0.30  # purse reserved per unfilled mandatory squad slot

# Standard IPL auction base-price tiers (INR)
IPL_BASE_TIERS_INR = (
    3_000_000,
    4_000_000,
    5_000_000,
    7_500_000,
    10_000_000,
    15_000_000,
    20_000_000,
)


def snap_base_price_inr(raw_inr: float | int | None) -> int:
    """Map any raw value to the nearest valid IPL base-price tier (min ₹30 Lakh)."""
    raw = int(float(raw_inr or IPL_BASE_TIERS_INR[0]))
    if raw <= IPL_BASE_TIERS_INR[0]:
        return IPL_BASE_TIERS_INR[0]
    chosen = IPL_BASE_TIERS_INR[0]
    for tier in IPL_BASE_TIERS_INR:
        if tier <= raw:
            chosen = tier
        else:
            break
    return chosen


def is_valid_bid_cr(base_cr: float, bid_cr: float) -> bool:
    """True if bid equals base or is reachable via official increment slabs."""
    base = round(float(base_cr or 0), 2)
    bid = round(float(bid_cr or 0), 2)
    if bid < base:
        return False
    if bid == base:
        return True
    cursor = base
    for _ in range(5000):
        if cursor >= bid - 0.001:
            return abs(cursor - bid) < 0.011
        cursor = round(cursor + bid_increment_cr(cursor), 2)
    return False


def normalize_room_state(room: dict) -> None:
    """Back-fill IPL fields on rooms saved before rule upgrades."""
    franchises = list(room.get("budgets") or room.get("cpu_teams") or [])
    squads = room.setdefault("team_squads", {})
    for team in franchises:
        entry = squads.setdefault(team, empty_squad_entry())
        entry.setdefault("count", 0)
        entry.setdefault("roles", [])
        entry.setdefault("overseas", 0)
    for team, budget in list(room.get("budgets", {}).items()):
        if budget is None:
            room["budgets"][team] = PURSE_CR


def bid_increment_cr(current_bid_cr: float) -> float:
    """
    Official incremental bids (BCCI):
    - Up to ₹1 Cr: ₹5 Lakh
    - ₹1 Cr – ₹2 Cr: ₹10 Lakh
    - ₹2 Cr – ₹5 Cr: ₹20 Lakh
    - Above ₹5 Cr: ₹25 Lakh
    """
    bid = float(current_bid_cr or 0)
    if bid < 1.0:
        return 0.05
    if bid < 2.0:
        return 0.10
    if bid < 5.0:
        return 0.20
    return 0.25


def next_bid_cr(current_bid_cr: float, *, opening: bool = False) -> float:
    """Opening bid equals base price; each raise uses the official slab."""
    bid = round(float(current_bid_cr or 0), 2)
    if opening:
        return bid
    return round(bid + bid_increment_cr(bid), 2)


def hammer_phrase(seconds_left: float) -> str:
    """Auctioneer 'going once / twice / sold' cadence."""
    s = float(seconds_left or 0)
    if s <= 0:
        return "SOLD!"
    if s <= 3:
        return "Going twice…"
    if s <= 6:
        return "Going once…"
    return "Bidding open"


def is_overseas_player(player: dict) -> bool:
    """Overseas if birth place / country is set and not India."""
    place = (
        player.get("birth_place")
        or player.get("country")
        or (player.get("stats") or {}).get("birth_place")
        or ""
    ).strip()
    if not place:
        return False
    low = place.lower()
    if "india" in low:
        return False
    indian_cities = (
        "mumbai",
        "delhi",
        "chennai",
        "kolkata",
        "bangalore",
        "bengaluru",
        "hyderabad",
        "pune",
        "ahmedabad",
        "jaipur",
        "mohali",
        "chandigarh",
        "ranchi",
        "indore",
        "nagpur",
        "kanpur",
        "lucknow",
    )
    return not any(c in low for c in indian_cities)


def squad_counts(room: dict, team: str) -> tuple[int, int]:
    sq = room.get("team_squads", {}).get(team, {})
    total = int(sq.get("count", 0) or 0)
    overseas = int(sq.get("overseas", 0) or 0)
    return total, overseas


def purse_reserve_cr(room: dict, team: str) -> float:
    """Minimum purse to keep for unfilled mandatory slots (18-player floor)."""
    total, _ = squad_counts(room, team)
    slots_to_fill = max(0, SQUAD_MIN - total)
    return round(slots_to_fill * MIN_SLOT_RESERVE_CR, 2)


def max_affordable_bid_cr(room: dict, team: str) -> float:
    budget = float(room.get("budgets", {}).get(team, 0) or 0)
    return round(max(0.0, budget - purse_reserve_cr(room, team)), 2)


def can_team_bid(
    room: dict, team: str, amount_cr: float, player: dict | None
) -> tuple[bool, str]:
    total, overseas = squad_counts(room, team)
    if total >= SQUAD_MAX:
        return False, f"{team} squad is full ({SQUAD_MAX} players — IPL limit)."
    budget = float(room.get("budgets", {}).get(team, 0) or 0)
    if amount_cr > budget:
        return False, f"Insufficient purse (₹{budget:.2f} Cr remaining)."
    reserve = purse_reserve_cr(room, team)
    if amount_cr > budget - reserve and total < SQUAD_MIN:
        return (
            False,
            f"Must reserve ₹{reserve:.2f} Cr to complete the {SQUAD_MIN}-player squad.",
        )
    if player and is_overseas_player(player):
        if overseas >= OVERSEAS_MAX:
            return False, f"Overseas quota full ({OVERSEAS_MAX} per IPL squad)."
    return True, ""


def base_price_cr_from_raw(raw_inr: float | int | None) -> float:
    raw = snap_base_price_inr(raw_inr)
    return round(max(MIN_BASE_PRICE_CR, raw / 10_000_000.0), 2)


def empty_squad_entry() -> dict:
    return {"count": 0, "roles": [], "overseas": 0}
