"""
Triple-pass player stat validation, role classification, and image resolution.
Used by predictor page and live auction simulation for consistent professional output.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

import requests

import player_identity_registry as pir
import player_role_registry as prr


def _f(val, default=0.0) -> float:
    try:
        return float(val) if val is not None else default
    except (TypeError, ValueError):
        return default


def _bowl_specialist(hint: str) -> bool:
    h = (hint or "").lower()
    if h in ("spinner", "pacer"):
        return True
    return any(
        k in h
        for k in (
            "fast",
            "medium-fast",
            "left-arm fast",
            "legbreak",
            "googly",
            "wrist",
            "orthodox",
            "offbreak",
            "spin",
            "seam",
            "pacer",
        )
    )


def compute_skill_scores(data: Dict[str, Any]) -> Tuple[float, float]:
    """Batting and bowling contribution scores (0–100)."""
    matches = max(1.0, _f(data.get("matches", 1), 1))
    runs = _f(data.get("runs", 0))
    wickets = _f(data.get("wickets", 0))
    sr = _f(data.get("strike_rate", 0))
    econ = _f(data.get("economy", 0))
    recent_runs = _f(data.get("recent_runs", 0))
    recent_wickets = _f(data.get("recent_wickets", 0))

    r_per_m = runs / matches
    w_per_m = wickets / matches

    batting = min(
        100.0,
        (r_per_m * 3.2)
        + (sr * 0.28)
        + min(35.0, recent_runs / 12.0)
        + (12.0 if runs >= 2000 else 0.0),
    )
    bowling = 0.0
    if wickets > 0 or econ > 0:
        econ_term = max(0.0, (11.0 - econ) * 9.0) if econ > 0 else 0.0
        bowling = min(
            100.0,
            (w_per_m * 42.0)
            + econ_term
            + min(30.0, recent_wickets * 10.0)
            + (15.0 if wickets >= 50 else 0.0),
        )
    return round(batting, 1), round(bowling, 1)


def pass1_sanitize_stats(data: Dict[str, Any], bowl_style_hint: str) -> Dict[str, Any]:
    """Remove cross-role noise from aggregated career rows."""
    out = dict(data)
    matches = max(1, int(_f(out.get("matches", 1), 1)))
    runs = int(_f(out.get("runs", 0)))
    wickets = int(_f(out.get("wickets", 0)))
    sr = _f(out.get("strike_rate", 0))
    econ = _f(out.get("economy", 0))
    specialist = _bowl_specialist(bowl_style_hint)

    r_per_m = runs / matches
    w_per_m = wickets / matches
    balls_bowled = int(_f(out.get("balls_bowled", 0)))
    real_bowler = balls_bowled >= 120 or (econ > 0 and econ <= 12.0 and wickets >= 8)

    # Impossible / placeholder economy for non-bowlers
    if wickets < 8 and (econ <= 0 or econ > 16):
        out["economy"] = 0.0
    if runs < 150 and wickets >= 20 and specialist:
        out["strike_rate"] = max(0.0, min(sr, 95.0))

    # Stale DB rows: batters with impossible wicket counts (skip genuine allrounders)
    if not real_bowler:
        if runs >= 1500 and wickets >= 25 and w_per_m < 0.55:
            out["wickets"] = min(wickets, max(0, int(matches * 0.2)))
        if runs >= 400 and wickets >= 15 and w_per_m < 0.35:
            out["wickets"] = min(wickets, 8)
        if runs >= 2200 and wickets >= 40 and r_per_m >= 18 and w_per_m < 0.45:
            out["wickets"] = min(wickets, max(8, int(matches * 0.25)))
    if wickets >= 50 and runs < 200:
        out["wickets"] = min(wickets, int(matches * 0.85))
    if wickets >= 20 and runs < 80:
        out["runs"] = min(runs, int(wickets * 3))

    # Part-time batting noise on specialist bowlers
    if specialist and wickets >= 25 and r_per_m < 10 and runs > 600:
        out["runs"] = min(runs, int(matches * 12))
        out["strike_rate"] = min(sr, 125.0) if sr > 125 else sr

    # Swapped-stat heuristic: very high wickets + very low runs per match
    if w_per_m >= 0.9 and r_per_m < 8 and runs > wickets * 3:
        out["runs"] = int(matches * 6)

    return out


def pass2_score_contributions(
    data: Dict[str, Any], bowl_style_hint: str
) -> Tuple[float, float]:
    return compute_skill_scores(data)


def pass3_classify_role(
    data: Dict[str, Any],
    bowl_style_hint: str,
    bat_score: float,
    bowl_score: float,
) -> Tuple[str, Optional[str], str]:
    """
    Returns (archetype, allrounder_subtype, role_label).
    allrounder_subtype: batting_ar | bowling_ar | balanced_ar | None
    """
    matches = max(1.0, _f(data.get("matches", 1), 1))
    runs = _f(data.get("runs", 0))
    wickets = _f(data.get("wickets", 0))
    sr = _f(data.get("strike_rate", 0))
    econ = _f(data.get("economy", 0))
    r_per_m = runs / matches
    w_per_m = wickets / matches
    specialist = _bowl_specialist(bowl_style_hint)
    bat_style = data.get("bat_style_short", "RHB")
    bowl_short = data.get("bowl_style_short", bowl_style_hint or "N/A")
    player = data.get("player_name") or ""

    # Part-time / occasional bowlers misread as specialist spinners
    part_time_bowler = (
        player not in pir.KNOWN_SPECIALIST_SPINNERS
        and prr.auction_type(player) != "BOWL"
        and wickets < 20
        and runs < 400
        and matches <= 25
        and (runs < 120 or r_per_m < 14)
    )

    # Clear bowler: bowling dominates, batting weak
    bowler_signal = (
        bowl_score >= 52
        and bat_score < 48
        and (wickets >= 20 or w_per_m >= 0.55)
        and (specialist or econ <= 9.5 or econ == 0)
    )
    # Elite bowling workload → specialist bowler (not batting allrounder label)
    elite_bowler_signal = (
        bowl_score >= 72
        and (bowl_score - bat_score) >= 22
        and wickets >= 40
        and (w_per_m >= 0.75 or (econ > 0 and econ <= 8.5))
    )
    # Clear batter
    batter_signal = (
        bat_score >= 52
        and bowl_score < 42
        and (runs >= 800 or r_per_m >= 16)
    ) or (runs >= 3500) or (r_per_m >= 24 and sr >= 120)

    # Dual contributor
    dual_signal = (
        bat_score >= 42
        and bowl_score >= 42
        and wickets >= 12
        and runs >= 400
    )

    if elite_bowler_signal:
        archetype = "bowler"
        subtype = None
    elif batter_signal and not bowler_signal and not dual_signal:
        archetype = "batter"
        subtype = None
    elif bowler_signal and not batter_signal and not part_time_bowler:
        archetype = "bowler"
        subtype = None
    elif part_time_bowler:
        archetype = "batter"
        subtype = None
    elif dual_signal or (
        bat_score >= 38 and bowl_score >= 38 and specialist and wickets >= 5
    ):
        archetype = "allrounder"
        if bat_score >= bowl_score + 14:
            subtype = "batting_ar"
        elif bowl_score >= bat_score + 14:
            subtype = "bowling_ar"
        else:
            subtype = "balanced_ar"
    elif specialist and wickets >= 10 and bowl_score > bat_score:
        archetype = "bowler"
        subtype = None
    elif r_per_m >= 14:
        archetype = "batter"
        subtype = None
    else:
        archetype = "bowler" if bowl_score >= bat_score else "batter"
        subtype = None

    archetype = prr.apply_auction_archetype(
        player,
        archetype,
        runs=runs,
        wickets=wickets,
        bowl_short=bowl_short,
    )
    if archetype == "allrounder" and prr.auction_type(player) == "BAT":
        archetype = "batter"
        subtype = None

    if archetype == "allrounder" and wickets < 5:
        archetype = "batter"
        subtype = None

    role_label = prr.suggest_realistic_role(
        player,
        archetype=archetype,
        subtype=subtype,
        bat_style=bat_style,
        bowl_short=bowl_short,
        runs=runs,
        wickets=wickets,
        sr=sr,
        econ=econ,
        r_per_m=r_per_m,
        w_per_m=w_per_m,
    )
    return archetype, subtype, role_label


def _bowler_role_phrase(bowl_short: str) -> str:
    """Readable bowling role phrase (avoids 'Strike Spinner' for pacers)."""
    if bowl_short == "Pacer":
        return "pace bowler"
    if bowl_short == "Spinner":
        return "spinner"
    if bowl_short == "Part-time":
        return "seam bowler"
    return bowl_short.lower()


def _build_role_label(
    archetype: str,
    subtype: Optional[str],
    data: Dict[str, Any],
    bat_style: str,
    bowl_short: str,
    sr: float,
    econ: float,
    r_per_m: float,
    w_per_m: float,
) -> str:
    player = data.get("player_name") or ""
    if player in prr.CURATED_PLAYER_ROLES:
        return prr.CURATED_PLAYER_ROLES[player]

    wkts = int(_f(data.get("wickets", 0)))
    runs_total = int(_f(data.get("runs", 0)))
    if (
        archetype == "batter"
        and wkts >= 3
        and bowl_short in ("Pacer", "Part-time")
        and runs_total < 3500
        and r_per_m < 22
    ):
        kind = _bowler_role_phrase(bowl_short)
        return f"Lower-order batter — occasional {kind} ({bat_style})"

    if archetype == "bowler":
        kind = _bowler_role_phrase(bowl_short)
        if econ > 0 and econ < 7.5 and bowl_short == "Spinner":
            return f"Economical {kind}"
        if w_per_m >= 0.85:
            return f"Strike {kind}"
        if econ > 9.2:
            return f"High-risk {kind}"
        return f"Franchise {kind}"

    if archetype == "allrounder":
        if subtype == "batting_ar":
            if sr > 145:
                return f"Batting All-Rounder — Hitter ({bat_style}/{bowl_short})"
            return f"Batting All-Rounder ({bat_style}/{bowl_short})"
        if subtype == "bowling_ar":
            if w_per_m >= 0.95:
                return f"Bowling All-Rounder — Strike ({bat_style}/{bowl_short})"
            return f"Bowling All-Rounder ({bat_style}/{bowl_short})"
        return f"Genuine All-Rounder ({bat_style}/{bowl_short})"

    # batter
    recent_runs = _f(data.get("recent_runs", 0))
    runs = _f(data.get("runs", 0))
    age = _f(data.get("estimated_age", 25))

    if sr >= 138 and recent_runs >= 350 and runs < 5000:
        return f"Attacking top-order ({bat_style})"
    if sr > 145 and r_per_m >= 20 and recent_runs >= 200:
        return f"Attacking top-order ({bat_style})"
    if sr > 145 and age <= 26 and recent_runs >= 500:
        return f"Attacking top-order ({bat_style})"
    if sr > 145 and r_per_m < 18:
        return f"Finisher ({bat_style})"
    if sr > 145:
        return f"Power-hitter ({bat_style})"
    if sr < 125 and runs > 2000:
        return f"Anchor ({bat_style})"
    if r_per_m > 25:
        return f"Top-order ({bat_style})"
    return f"Middle-order ({bat_style})"


def thesis_value_index(consistency_metric: float) -> int:
    """
    Map DB consistency_metric (normalized thesis value_score, ~0.12–0.35) to 0–100.
    Higher = stronger, more stable IPL career value in the thesis package.
    """
    lo, hi = 0.12, 0.35
    c = float(consistency_metric or lo)
    if c > 2.0:
        return int(max(0, min(100, round(c))))
    if c <= lo:
        return 0
    if c >= hi:
        return 100
    return int(round((c - lo) / (hi - lo) * 100))


def build_ml_feature_cards(
    stats: Dict[str, Any], archetype: str
) -> List[Dict[str, str]]:
    """Human-readable ML feature rows for the player profile UI."""
    matches = int(_f(stats.get("matches", 0)))
    seasons = max(1, round(matches / 14)) if matches else 0
    vi = thesis_value_index(stats.get("consistency", stats.get("consistency_metric", 0)))
    cards = [
        {
            "label": "IPL seasons (est.)",
            "value": str(seasons),
            "hint": "Career performance data",
        },
        {
            "label": "Recent runs (3 seasons)",
            "value": str(int(_f(stats.get("recent_runs", 0)))),
            "hint": "Recent form statistics",
        },
        {
            "label": "Value index",
            "value": f"{vi}/100",
            "hint": "Player profile metrics",
        },
    ]
    if archetype == "bowler":
        cards.insert(
            1,
            {
                "label": "Career economy",
                "value": f"{_f(stats.get('economy', 0)):.2f}",
                "hint": "Career performance data",
            },
        )
    elif archetype == "batter":
        cards.insert(
            1,
            {
                "label": "Career strike rate",
                "value": f"{_f(stats.get('strike_rate', 0)):.1f}",
                "hint": "Career performance data",
            },
        )
    else:
        cards.insert(
            1,
            {
                "label": "Runs / Wickets",
                "value": f"{int(_f(stats.get('runs', 0)))} / {int(_f(stats.get('wickets', 0)))}",
                "hint": "Career performance data",
            },
        )
    return cards


def inr_display_cr(value_inr: Any) -> str:
    v = _f(value_inr, 0)
    if v <= 0:
        return "0.00"
    if v < 500:
        return f"{v:.2f}"
    return f"{v / 10000000.0:.2f}"


def build_display_stats(
    stats: Dict[str, Any], archetype: str, subtype: Optional[str]
) -> Dict[str, Any]:
    """Role-appropriate stats for auction UI (avoids intermixed presentation)."""
    matches = int(_f(stats.get("matches", 0)))
    ipl_matches = int(_f(stats.get("ipl_matches", matches)))
    seasons_est = int(_f(stats.get("seasons_est", 0)))
    if seasons_est <= 0 and matches > 0:
        seasons_est = max(1, round(matches / 14))
    if ipl_matches > 0:
        matches_label = f"<strong>{ipl_matches}</strong> IPL matches"
        display_matches = ipl_matches
    else:
        matches_label = (
            f"<strong>~{seasons_est}</strong> IPL seasons (est.)"
            if seasons_est
            else f"<strong>{matches}</strong> appearances (est.)"
        )
        display_matches = matches

    base = {
        "matches": display_matches,
        "ipl_matches": ipl_matches,
        "seasons_est": seasons_est,
        "matches_label": matches_label,
        "recent_runs": int(_f(stats.get("recent_runs", 0))),
        "recent_wickets": int(_f(stats.get("recent_wickets", 0))),
        "value_index": thesis_value_index(
            stats.get("consistency", stats.get("consistency_metric", 0))
        ),
    }
    if archetype == "bowler":
        base.update(
            {
                "wickets": int(_f(stats.get("wickets", 0))),
                "economy": round(_f(stats.get("economy", 0)), 2),
                "bowling_strike_rate": _estimate_bowling_sr(stats),
                "runs": int(_f(stats.get("runs", 0))),
                "strike_rate": round(_f(stats.get("strike_rate", 0)), 2),
                "primary_line": "Bowling",
            }
        )
    elif archetype == "batter":
        base.update(
            {
                "runs": int(_f(stats.get("runs", 0))),
                "strike_rate": round(_f(stats.get("strike_rate", 0)), 2),
                "wickets": int(_f(stats.get("wickets", 0))),
                "economy": round(_f(stats.get("economy", 0)), 2),
                "primary_line": "Batting",
            }
        )
    else:
        base.update(
            {
                "runs": int(_f(stats.get("runs", 0))),
                "strike_rate": round(_f(stats.get("strike_rate", 0)), 2),
                "wickets": int(_f(stats.get("wickets", 0))),
                "economy": round(_f(stats.get("economy", 0)), 2),
                "bowling_strike_rate": _estimate_bowling_sr(stats),
                "primary_line": "Batting + Bowling",
                "allrounder_type": subtype or "balanced_ar",
            }
        )
    return base


def _estimate_bowling_sr(stats: Dict[str, Any]) -> float:
    wickets = _f(stats.get("wickets", 0))
    matches = max(1.0, _f(stats.get("matches", 1), 1))
    if wickets <= 0:
        return 0.0
    # Approximate balls per wicket from economy if balls unknown
    econ = _f(stats.get("economy", 0))
    if econ > 0:
        return round((120.0 / econ) * (matches * 4 / max(wickets, 1)), 1)
    return round((matches * 24.0) / wickets, 1)


def tri_pass_player_profile(
    raw: Dict[str, Any], bat_style: str = "RHB", bowl_style: str = "N/A"
) -> Dict[str, Any]:
    """
    Full pipeline: sanitize → score → classify.
    """
    ipl_m = int(_f(raw.get("ipl_matches", 0)))
    seasons_est = int(_f(raw.get("seasons_est", 0)))
    matches = int(_f(raw.get("matches", raw.get("matches_played", 0))))
    if seasons_est <= 0 and matches > 0:
        seasons_est = max(1, round((ipl_m or matches) / 14))

    payload = {
        "matches": matches,
        "ipl_matches": ipl_m,
        "seasons_est": seasons_est,
        "runs": raw.get("runs", raw.get("total_runs", 0)),
        "wickets": raw.get("wickets", raw.get("total_wickets", 0)),
        "strike_rate": raw.get("strike_rate", raw.get("career_strike_rate", 0)),
        "economy": raw.get("economy", raw.get("career_economy", 0)),
        "recent_runs": raw.get("recent_runs", 0),
        "recent_wickets": raw.get("recent_wickets", 0),
        "catches": raw.get("catches", raw.get("total_catches", 0)),
        "consistency": raw.get("consistency", raw.get("consistency_metric", 0)),
        "estimated_age": raw.get("estimated_age", 25),
        "years_inactive": raw.get("years_inactive", 0),
        "base_price": raw.get("base_price", 2000000),
        "bowl_style_hint": bowl_style,
        "bat_style_short": bat_style,
        "bowl_style_short": bowl_style,
        "player_name": raw.get("player_name", ""),
        "balls_bowled": raw.get("balls_bowled", 0),
    }
    p1 = pass1_sanitize_stats(payload, bowl_style)
    p1["player_name"] = raw.get("player_name", "")
    bat_score, bowl_score = pass2_score_contributions(p1, bowl_style)
    archetype, subtype, role_label = pass3_classify_role(
        p1, bowl_style, bat_score, bowl_score
    )
    display = build_display_stats(p1, archetype, subtype)
    return {
        "stats": p1,
        "archetype": archetype,
        "allrounder_subtype": subtype,
        "role_label": role_label,
        "bat_score": bat_score,
        "bowl_score": bowl_score,
        "display_stats": display,
    }


WIKI_TITLE_OVERRIDES: Dict[str, str] = {
    "Rohit Sharma": "Rohit_Sharma_(cricketer)",
    "MS Dhoni": "MS_Dhoni",
    "Hardik Pandya": "Hardik_Pandya_(cricketer)",
    "Virat Kohli": "Virat_Kohli",
    "Jasprit Bumrah": "Jasprit_Bumrah",
    "Ravindra Jadeja": "Ravindra_Jadeja",
    "KL Rahul": "KL_Rahul",
    "Shubman Gill": "Shubman_Gill",
    "Suryakumar Yadav": "Suryakumar_Yadav",
    "Rishabh Pant": "Rishabh_Pant",
    "Ben Stokes": "Ben_Stokes",
    "David Warner": "David_Warner_(cricketer)",
}


DIRECT_PLAYER_IMAGE_URLS: Dict[str, str] = {
    "Virat Kohli": "/static/img/virat-kohli.png",
    "Rohit Sharma": (
        "https://upload.wikimedia.org/wikipedia/commons/a/a6/"
        "Rohit_Sharma_at_the_2018_IPL_Opening_ceremony.jpg"
    ),
}


def _is_plausible_player_photo(url: str, player_name: str) -> bool:
    """Reject Wikipedia thumbnails that are not the cricketer (wrong disambiguation)."""
    u = (url or "").lower()
    if not u:
        return False
    bad = (
        "ig_",
        "instagram",
        "prime_minister",
        "modi_with",
        "logo.svg",
        "emblem",
        "flag_of",
        "coat_of_arms",
        "cabinet",
        "portrait_of_the",
    )
    if any(b in u for b in bad):
        return False
    tokens = [p.lower() for p in player_name.replace(".", " ").split() if len(p) > 2]
    if tokens and any(t in u for t in tokens):
        return True
    cricket = (
        "cricket",
        "ipl",
        "batsman",
        "bowler",
        "stadium",
        "wicket",
        "cricketer",
        "t20",
        "odi",
    )
    return any(c in u for c in cricket)


def _wiki_summary_image(title: str, player_name: str = "") -> Optional[str]:
    from urllib.parse import quote

    slug = quote(title.replace(" ", "_"), safe="()")
    url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{slug}"
    resp = requests.get(url, timeout=4, headers={"User-Agent": "IPL-Auction-Thesis/1.0"})
    if resp.status_code != 200:
        return None
    data = resp.json()
    page_title = (data.get("title") or "").lower()
    desc = (data.get("description") or "").lower()
    extract = (data.get("extract") or "").lower()
    if any(
        bad in page_title
        for bad in ("prime minister", "president", "minister of", "cabinet")
    ):
        return None
    if player_name:
        surname = player_name.split()[-1].lower()
        if surname not in page_title and surname not in desc:
            return None
    cricketish = any(
        k in desc or k in extract
        for k in ("cricketer", "cricket", "batsman", "bowler", "wicket-keeper", "ipl")
    )
    if not cricketish and "(cricketer)" not in title:
        return None
    src = None
    if "thumbnail" in data:
        src = data["thumbnail"].get("source", "")
        if src:
            src = re.sub(r"/\d+px-", "/480px-", src)
    elif "originalimage" in data:
        src = data["originalimage"].get("source")
    if src and player_name and not _is_plausible_player_photo(src, player_name):
        return None
    return src


def get_player_wiki_image(player_name: str) -> Optional[str]:
    candidates = []
    if player_name in WIKI_TITLE_OVERRIDES:
        candidates.append(WIKI_TITLE_OVERRIDES[player_name])
    base = player_name.replace(" ", "_")
    candidates.extend([f"{base}_(cricketer)", f"{base}_(Indian_cricketer)", base])
    seen = set()
    for title in candidates:
        if title in seen:
            continue
        seen.add(title)
        try:
            img = _wiki_summary_image(title, player_name)
            if img:
                return img
        except Exception:
            continue
    return None


def resolve_player_image_urls(
    player_name: str,
    *,
    face_image_id: Optional[str] = None,
    espn_player_id: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Ordered image candidates; frontend uses onerror to walk the chain.
    """
    from urllib.parse import quote_plus

    encoded = quote_plus(player_name)
    chain: List[str] = []

    if player_name in DIRECT_PLAYER_IMAGE_URLS:
        chain.append(DIRECT_PLAYER_IMAGE_URLS[player_name])

    if espn_player_id:
        chain.append(
            f"https://a.espncdn.com/i/headshots/cricket/players/full/{espn_player_id}.png"
        )
    avatar = (
        f"https://ui-avatars.com/api/?name={encoded}"
        "&background=15233d&color=d9e7ff&size=400&bold=true&format=png"
    )

    wiki = get_player_wiki_image(player_name)
    if wiki and _is_plausible_player_photo(wiki, player_name):
        chain.append(wiki)
    if face_image_id:
        chain.append(f"https://www.cricbuzz.com/a/img/v1/i1/c{face_image_id}/i.jpg")

    if not chain:
        chain.append(avatar)
    elif avatar not in chain:
        chain.append(avatar)

    return {"primary": chain[0], "fallbacks": chain[1:], "all": chain}
