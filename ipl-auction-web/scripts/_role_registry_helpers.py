# Players listed as BOWL in auction but primarily batters in IPL usage
BOWLING_PROFILE_BATTERS = frozenset({"Arjun Tendulkar"})


def auction_type(player_name: str) -> str:
    return AUCTION_PLAYER_TYPE.get(player_name, "BAT")


def auction_archetype_hint(player_name: str) -> Optional[str]:
    t = auction_type(player_name)
    if t == "BOWL":
        return "bowler"
    if t == "BAT":
        return "batter"
    if t == "AR":
        return "allrounder"
    return None


def apply_auction_archetype(
    player_name: str,
    archetype: str,
    *,
    runs: float,
    wickets: float,
    bowl_short: str,
) -> str:
    """Align archetype with 2025 auction role + IPL usage."""
    if player_name in BOWLING_PROFILE_BATTERS:
        return "batter"
    t = auction_type(player_name)
    w, r = float(wickets or 0), float(runs or 0)
    if t == "BOWL":
        if w >= 10 or (bowl_short == "Pacer" and w >= 6):
            return "bowler"
        if r < 120:
            return "batter"
    if t == "BAT":
        if r >= 120 or w < 10:
            return "batter"
    if t == "AR":
        if r >= 300 or w >= 12:
            return "allrounder"
        if r >= 80 and w >= 5:
            return "allrounder"
    return archetype


def suggest_realistic_role(
    player_name: str,
    *,
    archetype: str,
    subtype: Optional[str],
    bat_style: str,
    bowl_short: str,
    runs: float,
    wickets: float,
    sr: float,
    econ: float,
    r_per_m: float,
    w_per_m: float,
) -> str:
    """Role label for all 150 players — curated first, else auction-type rules."""
    if player_name in CURATED_PLAYER_ROLES:
        return CURATED_PLAYER_ROLES[player_name]

    t = auction_type(player_name)
    bowl = bowl_short or "N/A"

    if archetype == "bowler":
        if bowl == "Spinner":
            if econ > 0 and econ < 7.5:
                return f"Economical spinner ({bat_style})"
            if w_per_m >= 0.85:
                return f"Strike spinner ({bat_style})"
            if econ > 9.2:
                return f"High-risk spinner ({bat_style})"
            return f"Franchise spinner ({bat_style})"
        if bowl == "Pacer":
            if w_per_m >= 0.85:
                return f"Strike pace bowler ({bat_style})"
            if econ > 9.2:
                return f"High-risk pace bowler ({bat_style})"
            return f"Franchise pace bowler ({bat_style})"
        return f"Franchise bowler ({bat_style})"

    if archetype == "allrounder":
        if subtype == "batting_ar":
            return f"Batting all-rounder ({bat_style}/{bowl})"
        if subtype == "bowling_ar":
            return f"Bowling all-rounder ({bat_style}/{bowl})"
        return f"Genuine all-rounder ({bat_style}/{bowl})"

    if sr >= 145 and r_per_m >= 18:
        return f"Finisher / hitter ({bat_style})"
    if sr >= 138 and runs >= 800:
        return f"Middle-order hitter ({bat_style})"
    if r_per_m >= 22 or runs >= 3500:
        return f"Top-order anchor ({bat_style})"
    if r_per_m >= 16:
        return f"Top-order batter ({bat_style})"
    if wickets >= 3 and bowl in ("Pacer", "Spinner", "Part-time"):
        kind = "pace" if bowl == "Pacer" else "spin"
        return f"Middle-order batter — part-time {kind} ({bat_style})"
    if t == "AR":
        return f"Middle-order batter ({bat_style})"
    return f"Middle-order batter ({bat_style})"
