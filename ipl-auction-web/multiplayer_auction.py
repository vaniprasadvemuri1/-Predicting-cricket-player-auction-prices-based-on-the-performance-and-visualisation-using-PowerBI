"""
Online multiplayer auction rooms — separate from single-player SIMULATION_STATE.
Each human joins from their own laptop via room code + LAN/Wi‑Fi URL.
"""

from __future__ import annotations

import json
import os
import random
import string
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from flask import (
    Blueprint,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from sqlalchemy import text

import ipl_auction_rules as ipl

bp = Blueprint("multiplayer", __name__, url_prefix="/multi")

ROOMS_DIR = Path(__file__).resolve().parent / "multiplayer_rooms"
LOT_TIMER_SEC = ipl.LOT_TIMER_SEC
AUTO_NEXT_SEC = ipl.AUTO_NEXT_SEC
_room_locks: dict[str, threading.Lock] = {}
_deps: dict = {}


def register(flask_app, deps):
    """Wire blueprint into the Flask app without touching single-player routes."""
    global _deps
    _deps = deps
    if not flask_app.secret_key:
        flask_app.secret_key = os.environ.get(
            "FLASK_SECRET_KEY", "thesis-ipl-multiplayer-dev-key"
        )
    ROOMS_DIR.mkdir(exist_ok=True)
    flask_app.register_blueprint(bp)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_iso(ts: str) -> datetime | None:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _reset_lot_timer(room: dict) -> None:
    room["lot_deadline"] = (_utc_now() + timedelta(seconds=LOT_TIMER_SEC)).isoformat()


def _schedule_auto_next(room: dict) -> None:
    room["auto_next_at"] = (_utc_now() + timedelta(seconds=AUTO_NEXT_SEC)).isoformat()


def _deadline_elapsed(room: dict, key: str) -> bool:
    ts = _parse_iso(room.get(key) or "")
    if not ts:
        return False
    return _utc_now() >= ts


def _seconds_until(room: dict, key: str) -> float:
    ts = _parse_iso(room.get(key) or "")
    if not ts:
        return 0.0
    return max(0.0, (ts - _utc_now()).total_seconds())


def _resolve_open_lot(room: dict) -> bool:
    """Timer expired with no human/franchise bid — lot goes unsold (IPL hammer rule)."""
    if _cpu_turn(room):
        _reset_lot_timer(room)
        room["auction_history"].append("Auctioneer: CPU opens the bidding.")
        return True
    _finalize_sale(room, "Unsold", 0, "unsold")
    room["auction_history"].append(
        f"Auctioneer: No bids in {LOT_TIMER_SEC}s — player goes UNSOLD."
    )
    _schedule_auto_next(room)
    return True


def _tick_auction_clock(room: dict) -> bool:
    """Advance timed lots — 10s to sell, then auto-next player."""
    if room.get("phase") != "auction":
        return False
    status = room.get("current_status")
    if status in ("sold", "unsold"):
        if _deadline_elapsed(room, "auto_next_at"):
            _next_player(room)
            room.pop("auto_next_at", None)
            return True
        return False
    if status != "ongoing":
        return False
    if not room.get("lot_deadline"):
        _reset_lot_timer(room)
        return True
    if not _deadline_elapsed(room, "lot_deadline"):
        return False
    leader = room.get("current_bidder", "Auctioneer")
    if leader == "Auctioneer":
        return _resolve_open_lot(room)
    _finalize_sale(room, leader, room["current_bid"], "Sold")
    room["auction_history"].append(
        f"Auctioneer: SOLD! {LOT_TIMER_SEC}s elapsed — {leader} wins the lot."
    )
    _schedule_auto_next(room)
    return True


def _lock_for(code: str) -> threading.Lock:
    if code not in _room_locks:
        _room_locks[code] = threading.Lock()
    return _room_locks[code]


def _new_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    for _ in range(50):
        code = "".join(random.choices(alphabet, k=6))
        if not (ROOMS_DIR / f"{code}.json").exists():
            return code
    return uuid.uuid4().hex[:6].upper()


def _room_path(code: str) -> Path:
    return ROOMS_DIR / f"{code.upper()}.json"


def _load_room(code: str) -> dict | None:
    path = _room_path(code)
    if not path.exists():
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            room = json.load(f)
        ipl.normalize_room_state(room)
        return room
    except Exception:
        return None


def _save_room(room: dict) -> None:
    code = room["code"]
    path = _room_path(code)
    temp = path.with_suffix(".tmp")
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(room, f, default=str)
    os.replace(temp, path)


def _fresh_room(code: str, host_id: str, host_name: str) -> dict:
    return {
        "code": code,
        "host_id": host_id,
        "phase": "lobby",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "players": {
            host_id: {
                "display_name": host_name,
                "team": None,
                "is_host": True,
            }
        },
        "human_teams": {},
        "cpu_teams": list(_deps["franchises"]),
        "budgets": {t: ipl.PURSE_CR for t in _deps["franchises"]},
        "team_squads": {t: ipl.empty_squad_entry() for t in _deps["franchises"]},
        "auction_history": [],
        "sold_players": [],
        "unsold_players_list": [],
        "available_players": [],
        "total_player_pool": 0,
        "players_processed": 0,
        "auction_season": "IPL 2026",
        "current_player": None,
        "current_bid": 0.0,
        "current_bidder": "Auctioneer",
        "current_status": "waiting",
        "passed_teams": [],
    }


def _player_id() -> str:
    pid = session.get("mp_pid")
    if not pid:
        pid = str(uuid.uuid4())
        session["mp_pid"] = pid
    return pid


def _team_taken(room: dict, team: str, except_pid: str | None = None) -> bool:
    for pid, p in room["players"].items():
        if pid == except_pid:
            continue
        if p.get("team") == team:
            return True
    return False


def _human_teams(room: dict) -> list[str]:
    return [p["team"] for p in room["players"].values() if p.get("team")]


def _sync_cpu_teams(room: dict) -> None:
    humans = set(_human_teams(room))
    room["human_teams"] = {
        p["team"]: pid for pid, p in room["players"].items() if p.get("team")
    }
    room["cpu_teams"] = [t for t in _deps["franchises"] if t not in humans]


def _prune_incomplete_players(room: dict) -> bool:
    """Drop abandoned joins (name only, no team) so they don't block Start."""
    removed = False
    for opid, p in list(room["players"].items()):
        if p.get("is_host"):
            continue
        if not p.get("team"):
            del room["players"][opid]
            removed = True
    if removed:
        _sync_cpu_teams(room)
    return removed


def _start_readiness(room: dict) -> tuple[bool, str]:
    host = room["players"].get(room["host_id"], {})
    if not host.get("team"):
        return False, "Pick your franchise first."
    waiting = [
        p["display_name"]
        for p in room["players"].values()
        if not p.get("team") and not p.get("is_host")
    ]
    if waiting:
        names = ", ".join(waiting)
        return False, f"Waiting for {names} to pick a team…"
    ready = sum(1 for p in room["players"].values() if p.get("team"))
    if ready < 1:
        return False, "Pick your franchise first."
    if ready < 2:
        return True, "Ready — start solo (CPU fills other teams) or wait for friends."
    return True, f"Ready — {ready} players. Press Start when you want."


def _team_interest(room: dict, team: str, player: dict, current_bid: float) -> int:
    strategies = _deps["team_strategies"]
    strategy = strategies.get(team, {})
    squad = room["team_squads"].get(team, ipl.empty_squad_entry())
    budget = room["budgets"].get(team, 0)
    score = 50
    remaining_slots = max(1, ipl.SQUAD_MAX - squad["count"])
    avg_budget_per_slot = budget / remaining_slots
    if current_bid > budget:
        return 0
    if current_bid > budget * 0.4:
        score -= 40
    if current_bid > avg_budget_per_slot * 3:
        score -= 20
    player_role_desc = player.get("role", "")
    is_spinner = "Spin" in player.get("bowl_style", "") or "Spinner" in player_role_desc
    is_pacer = (
        "Fast" in player.get("bowl_style", "")
        or "Medium" in player.get("bowl_style", "")
        or "Pacer" in player_role_desc
    )
    is_batter = any(
        x in player_role_desc
        for x in ("Batter", "Finisher", "Top-Order", "Middle-Order", "Anchor")
    )
    current_spinners = sum(1 for r in squad["roles"] if "Spin" in r or "Spinner" in r)
    current_pacers = sum(1 for r in squad["roles"] if "Pacer" in r or "Fast" in r)
    current_batters = sum(
        1 for r in squad["roles"] if any(x in r for x in ("Batter", "Finisher", "Top-Order"))
    )
    if is_spinner and current_spinners > 4:
        score -= 30
    if is_pacer and current_pacers > 5:
        score -= 30
    if is_batter and current_batters > 7:
        score -= 30
    if is_spinner and current_spinners < 2:
        score += 20
    if is_pacer and current_pacers < 3:
        score += 20
    if is_batter and current_batters < 4:
        score += 20
    predicted_price = player.get("predicted_price", 1.0)
    stats = player.get("stats", {})
    perf_idx = _deps["calc_performance_index"](stats)
    usage_idx = _deps["calc_usage_score"](stats)
    score += (perf_idx - 50) * 0.25
    score += (usage_idx - 50) * 0.20
    if "aggressive" in strategy and predicted_price > 5.0:
        score += 15
    if "moneyball" in strategy and predicted_price < 3.0:
        score += 15
    if "bias_star" in strategy and predicted_price > 8.0:
        score += 20
    prev_market_cr = float(player.get("previous_market_price", 0) or 0)
    if prev_market_cr > 0:
        if current_bid < prev_market_cr * 0.85:
            score += 14
        elif current_bid > prev_market_cr * 1.20:
            score -= 12
    if current_bid < predicted_price * 0.5:
        score += 25
    elif current_bid > predicted_price * 1.1:
        penalty_factor = (current_bid - predicted_price) / max(predicted_price, 0.01)
        penalty = 30 + penalty_factor * 100
        if "aggressive" in strategy:
            penalty *= 0.5
        elif "unpredictable" in strategy:
            penalty *= 0.7
        score -= penalty
    score += random.randint(-5, 5)
    return max(0, min(100, int(score)))


def _cpu_turn(room: dict) -> bool:
    player = room["current_player"]
    if not player:
        return False
    current_bid = room["current_bid"]
    if room["current_bidder"] == "Auctioneer":
        next_bid = ipl.next_bid_cr(current_bid, opening=True)
    else:
        next_bid = ipl.next_bid_cr(current_bid, opening=False)
    strategies = _deps["team_strategies"]
    interested = []
    for team in room["cpu_teams"]:
        if team == room["current_bidder"]:
            continue
        ok, _ = ipl.can_team_bid(room, team, next_bid, player)
        if not ok:
            continue
        interest = _team_interest(room, team, player, next_bid)
        predicted = player.get("predicted_price", 1.0)
        strategy = strategies.get(team, {})
        max_multiplier = 1.15
        if "aggressive" in strategy:
            max_multiplier = 1.5
        if "conservative" in strategy:
            max_multiplier = 1.0
        if "moneyball" in strategy:
            max_multiplier = 0.9
        if "unpredictable" in strategy:
            max_multiplier = random.uniform(0.85, 1.45)
        stats = player.get("stats", {})
        perf_idx = _deps["calc_performance_index"](stats)
        usage_idx = _deps["calc_usage_score"](stats)
        if perf_idx >= 80 and usage_idx >= 60:
            max_multiplier += 0.15
        market_anchor = float(player.get("previous_market_price", 0) or 0)
        anchor_cap = market_anchor * 1.35 if market_anchor > 0 else predicted * 1.45
        team_max_bid = min(
            ipl.max_affordable_bid_cr(room, team),
            predicted * max_multiplier,
            anchor_cap,
        )
        if next_bid > team_max_bid:
            continue
        base_threshold = 40
        price_ratio = next_bid / predicted if predicted > 0 else 1
        dynamic_threshold = max(30, base_threshold + price_ratio * 30)
        if perf_idx >= 80:
            dynamic_threshold -= 6
        if interest > dynamic_threshold:
            interested.append((team, interest))
    if not interested:
        return False
    interested.sort(key=lambda x: x[1], reverse=True)
    candidates = interested[:3]
    weights = [c[1] for c in candidates]
    opponent = random.choices([c[0] for c in candidates], weights=weights, k=1)[0]
    room["current_bid"] = next_bid
    room["current_bidder"] = opponent
    room["auction_history"].append(f"{opponent}: Bid ₹{next_bid} Cr.")
    return True


def _load_auction_players(engine) -> list[str]:
    players = []
    with engine.connect() as conn:
        season_flag_exists = (
            conn.execute(
                text(
                    """
                SELECT 1 FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = 'web_player_stats'
                  AND column_name = 'is_ipl_2026'
            """
                )
            ).fetchone()
            is not None
        )
        if season_flag_exists:
            result = conn.execute(
                text(
                    """
                SELECT player_name FROM web_player_stats
                WHERE COALESCE(is_ipl_2026, false) = true
                ORDER BY player_name
            """
                )
            )
            players = [row[0] for row in result]
        if not players:
            result = conn.execute(
                text("SELECT player_name FROM web_player_stats ORDER BY player_name")
            )
            players = [row[0] for row in result]
    random.shuffle(players)
    return players


def _build_current_player(room: dict, player_name: str, player_data) -> None:
    raw_base = float(getattr(player_data, "base_price", None) or ipl.IPL_BASE_TIERS_INR[0])
    base_price_raw = ipl.snap_base_price_inr(max(float(_deps["sim_base_price"]), raw_base))
    view = _deps["build_player_predict_view"](
        player_name,
        player_data,
        use_ollama=True,
        base_price_raw_override=base_price_raw,
    )
    profile = view["profile"]
    canonical = profile["stats"]
    base_price_cr = ipl.base_price_cr_from_raw(base_price_raw)
    predicted_price_cr = view["prediction_cr"]
    if base_price_cr < 0.5:
        cpu_limit_factor = random.uniform(5.0, 10.0)
    elif base_price_cr < 2.0:
        cpu_limit_factor = random.uniform(2.0, 5.0)
    else:
        cpu_limit_factor = random.uniform(1.2, 2.0)
    ai_note = "Solid squad option."
    if predicted_price_cr > 10:
        ai_note = "Star player — expect competition."
    elif predicted_price_cr < 2:
        ai_note = "Budget buy for depth."
    if random.random() > 0.85:
        cpu_limit_factor *= 1.5
        ai_note = "Hot property — bidding war likely."
    room["current_player"] = {
        "name": player_name,
        "role": view["display_role"],
        "archetype": view["archetype"],
        "allrounder_subtype": view.get("allrounder_subtype"),
        "bat_style": view["bat_style"],
        "bowl_style": view["bowl_style"],
        "bat_score": view.get("bat_score"),
        "bowl_score": view.get("bowl_score"),
        "estimated_age": view["estimated_age"],
        "image_url": view["image_url"],
        "image_fallbacks": list(view["image_fallbacks"]),
        "image_initials": view["image_initials"],
        "base_price": round(base_price_cr, 2),
        "predicted_price": round(predicted_price_cr, 2),
        "prediction_cr": round(predicted_price_cr, 2),
        "prediction_meta": view["prediction_meta"],
        "previous_market_price": view["previous_market_cr"],
        "previous_market_cr": view["previous_market_cr"],
        "cpu_limit_factor": cpu_limit_factor,
        "ai_note": ai_note,
        "birth_place": getattr(player_data, "birth_place", "") or "",
        "is_overseas": ipl.is_overseas_player(
            {"birth_place": getattr(player_data, "birth_place", "")}
        ),
        "bio": getattr(player_data, "bio", ""),
        "teams_played": view.get("teams_played", []),
        "display_stats": view["display_stats"],
        "display_role": view["display_role"],
        "report": view["report"],
        "ml_feature_cards": view["ml_feature_cards"],
        "stats_source": view.get("stats_source", ""),
        "data_sources": view.get("data_sources", []),
        "value_index": view.get("value_index"),
        "seasons_est": view.get("seasons_est"),
        "status": view.get("status", "Active"),
        "stats": {
            **canonical,
            "consistency": float(getattr(player_data, "consistency_metric", 0) or 0),
            "bowl_style_hint": view["bowl_style"],
            "base_price": base_price_raw,
            "years_inactive": view.get("data", {}).get("years_inactive", 0)
            if isinstance(view.get("data"), dict)
            else getattr(player_data, "years_inactive", 0) or 0,
            "previous_market_price_raw": float(
                getattr(player_data, "last_sold_price", 0) or 0
            ),
            "archetype": view["archetype"],
            "allrounder_subtype": view.get("allrounder_subtype"),
        },
    }
    room["current_bid"] = base_price_cr
    room["current_bidder"] = "Auctioneer"
    room["current_status"] = "ongoing"
    room["passed_teams"] = []
    _reset_lot_timer(room)
    room.pop("auto_next_at", None)
    o_tag = " (Overseas)" if room["current_player"].get("is_overseas") else ""
    room["auction_history"].append(
        f"Auctioneer: {player_name}{o_tag} — base price ₹{base_price_cr:.2f} Cr. "
        f"Increments per IPL rules (+₹{ipl.bid_increment_cr(base_price_cr):.2f} Cr slab)."
    )


def _enrich_current_player(room: dict) -> None:
    """Fill missing presentation fields (e.g. after loading older room JSON)."""
    cp = room.get("current_player")
    if not cp or not cp.get("name"):
        return
    if cp.get("bat_score") is not None and cp.get("value_index") is not None:
        return
    base_raw = float((cp.get("stats") or {}).get("base_price", _deps["sim_base_price"]))
    view = _deps["build_player_predict_view"](
        cp["name"],
        use_ollama=bool((cp.get("prediction_meta") or {}).get("ollama_used")),
        base_price_raw_override=base_raw,
    )
    if not view:
        return
    cp.update(
        {
            "bat_score": view.get("bat_score"),
            "bowl_score": view.get("bowl_score"),
            "allrounder_subtype": view.get("allrounder_subtype"),
            "teams_played": view.get("teams_played", []),
            "stats_source": view.get("stats_source", ""),
            "data_sources": view.get("data_sources", []),
            "value_index": view.get("value_index"),
            "seasons_est": view.get("seasons_est"),
            "status": view.get("status", "Active"),
            "previous_market_cr": view.get("previous_market_cr"),
            "display_stats": view.get("display_stats", cp.get("display_stats")),
            "report": view.get("report", cp.get("report")),
            "ml_feature_cards": view.get("ml_feature_cards", cp.get("ml_feature_cards")),
        }
    )


def _next_player(room: dict) -> str | None:
    if not room["available_players"]:
        if room["unsold_players_list"]:
            room["available_players"] = room["unsold_players_list"][:]
            room["unsold_players_list"] = []
            room["auction_history"].append("System: Re-auctioning unsold players.")
            return _next_player(room)
        room["phase"] = "finished"
        room["current_status"] = "finished"
        room["current_player"] = None
        return "finished"
    player_name = room["available_players"].pop(0)
    room["players_processed"] = int(room.get("players_processed", 0)) + 1
    engine = _deps["engine"]
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT * FROM web_player_stats WHERE player_name = :name"),
            {"name": player_name},
        ).fetchone()
    if not row:
        return _next_player(room)
    _build_current_player(room, player_name, row)
    return "ok"


def _finalize_sale(room: dict, winner: str, price: float, status: str = "Sold") -> dict:
    if status == "Sold":
        price = round(float(price), 2)
        room["auction_history"].append(
            f"Auctioneer: SOLD! {room['current_player']['name']} to {winner} for ₹{price:.2f} Cr."
        )
        room["budgets"][winner] = round(room["budgets"][winner] - price, 2)
        role = room["current_player"].get("role", "Unknown")
        room["team_squads"][winner]["count"] += 1
        room["team_squads"][winner]["roles"].append(role)
        if ipl.is_overseas_player(room["current_player"]):
            room["team_squads"][winner]["overseas"] = (
                int(room["team_squads"][winner].get("overseas", 0)) + 1
            )
    else:
        room["auction_history"].append(
            f"Auctioneer: {room['current_player']['name']} unsold."
        )
        room["unsold_players_list"].append(room["current_player"]["name"])
    cp = room["current_player"]
    stats = cp.get("stats", {})
    room["sold_players"].append(
        {
            "name": cp["name"],
            "role": cp.get("role", "Unknown"),
            "price": price if status == "Sold" else 0,
            "winner": winner if status == "Sold" else "Unsold",
            "predicted_price": cp.get("predicted_price", 0),
            "status": status,
            "matches": stats.get("matches", 0),
        }
    )
    room["current_status"] = "sold" if status == "Sold" else "unsold"
    room.pop("lot_deadline", None)
    return {"status": room["current_status"], "winner": winner, "price": price}


def _public_view(room: dict, pid: str) -> dict:
    me = room["players"].get(pid, {})
    my_team = me.get("team")
    others_budgets = {
        t: b for t, b in room["budgets"].items() if t != my_team
    }
    can_start, start_reason = _start_readiness(room)
    cp = room.get("current_player") or {}
    timer_rem = round(_seconds_until(room, "lot_deadline"), 1) if room.get("current_status") == "ongoing" else 0
    opening = room.get("current_bidder") == "Auctioneer"
    next_bid = ipl.next_bid_cr(float(room.get("current_bid", 0) or 0), opening=opening)
    can_bid_flag = False
    if my_team and room.get("current_status") == "ongoing" and room.get("current_bidder") != my_team:
        if my_team not in room.get("passed_teams", []):
            ok, _ = ipl.can_team_bid(room, my_team, next_bid, cp)
            can_bid_flag = ok
    sq_total, sq_overseas = ipl.squad_counts(room, my_team) if my_team else (0, 0)
    return {
        "code": room["code"],
        "phase": room["phase"],
        "host_id": room["host_id"],
        "lot_seq": room.get("players_processed", 0),
        "current_player_name": cp.get("name"),
        "timer_remaining": timer_rem,
        "hammer_phrase": ipl.hammer_phrase(timer_rem),
        "next_bid_amount": next_bid,
        "purse_cr": ipl.PURSE_CR,
        "squad_count": sq_total,
        "squad_max": ipl.SQUAD_MAX,
        "overseas_count": sq_overseas,
        "overseas_max": ipl.OVERSEAS_MAX,
        "auto_next_in": round(_seconds_until(room, "auto_next_at"), 1)
        if room.get("current_status") in ("sold", "unsold")
        else 0,
        "lot_timer_sec": LOT_TIMER_SEC,
        "players": [
            {
                "name": p["display_name"],
                "team": p.get("team"),
                "is_host": p.get("is_host", False),
                "is_you": opid == pid,
            }
            for opid, p in room["players"].items()
        ],
        "cpu_teams": room["cpu_teams"],
        "my_team": my_team,
        "my_budget": room["budgets"].get(my_team, 0) if my_team else 0,
        "other_budgets": others_budgets,
        "current_player": room.get("current_player"),
        "current_bid": room.get("current_bid", 0),
        "current_bidder": room.get("current_bidder"),
        "current_status": room.get("current_status"),
        "auction_history": room.get("auction_history", [])[-40:],
        "sold_players": room.get("sold_players", []),
        "available_count": len(room.get("available_players", [])),
        "players_processed": room.get("players_processed", 0),
        "total_player_pool": room.get("total_player_pool", 0),
        "passed_teams": room.get("passed_teams", []),
        "is_host": pid == room["host_id"],
        "can_start": bool(pid == room["host_id"] and can_start),
        "start_blocked_reason": start_reason,
        "can_bid": can_bid_flag,
        "can_pass": bool(
            my_team
            and room.get("current_status") == "ongoing"
            and my_team not in room.get("passed_teams", [])
        ),
    }


def _get_lan_ip() -> str:
    import socket

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def _join_url_for_room(code: str) -> str:
    """Share link that works on other laptops (never 127.0.0.1)."""
    port = request.environ.get("SERVER_PORT", "5004")
    host = (request.host or "").split(":")[0]
    if host in ("127.0.0.1", "localhost", ""):
        host = _get_lan_ip()
    return f"http://{host}:{port}/multi/join/{code.upper()}"


def _taken_teams(room: dict) -> set[str]:
    return {p["team"] for p in room["players"].values() if p.get("team")}


def _suggested_guest_name(room: dict) -> str:
    return f"Player {len(room['players']) + 1}"


def _first_free_team(room: dict) -> str | None:
    taken = _taken_teams(room)
    for team in _deps["franchises"]:
        if team not in taken:
            return team
    return None


def _require_room_member(code: str, redirect_guest: bool = False):
    code = code.upper()
    room = _load_room(code)
    if not room:
        return None, None, ("Room not found.", 404)
    pid = _player_id()
    if pid not in room["players"]:
        if redirect_guest:
            return None, None, ("redirect_join", code)
        return None, None, ("You are not in this room. Use the join link from the host.", 403)
    return room, pid, None


@bp.route("/")
def multi_home():
    import team_logos as tlogos

    code = (request.args.get("code") or "").strip().upper()
    if code:
        return redirect(url_for("multiplayer.multi_join_page", code=code))
    return render_template(
        "multi_home.html",
        ipl_teams=tlogos.IPL_TEAMS,
        join_code="",
    )


@bp.route("/join/<code>")
def multi_join_page(code):
    import team_logos as tlogos

    code = code.strip().upper()
    room = _load_room(code)
    if not room:
        return render_template(
            "multi_join_room.html",
            code=code,
            room=None,
            error="Room not found. Ask the host for a new code.",
            lan_ip=_get_lan_ip(),
            ipl_teams=tlogos.IPL_TEAMS,
            taken_teams=set(),
            suggested_name="Player",
            finish_team_only=False,
        )
    if room["phase"] != "lobby":
        return render_template(
            "multi_join_room.html",
            code=code,
            room=room,
            error="This auction already started. Ask the host for a new room.",
            lan_ip=_get_lan_ip(),
            ipl_teams=tlogos.IPL_TEAMS,
            taken_teams=_taken_teams(room),
            suggested_name="Player",
            finish_team_only=False,
        )
    pid = _player_id()
    if pid in room["players"]:
        if room["players"][pid].get("team"):
            return redirect(url_for("multiplayer.multi_lobby", code=code))
        return render_template(
            "multi_join_room.html",
            code=code,
            room=room,
            error=None,
            lan_ip=_get_lan_ip(),
            join_url=_join_url_for_room(code),
            ipl_teams=tlogos.IPL_TEAMS,
            taken_teams=_taken_teams(room),
            suggested_name=room["players"][pid]["display_name"],
            finish_team_only=True,
        )
    return render_template(
        "multi_join_room.html",
        code=code,
        room=room,
        error=None,
        lan_ip=_get_lan_ip(),
        join_url=_join_url_for_room(code),
        ipl_teams=tlogos.IPL_TEAMS,
        taken_teams=_taken_teams(room),
        suggested_name=_suggested_guest_name(room),
        finish_team_only=False,
    )


@bp.route("/room/<code>/open")
def multi_room_open(code):
    """Public lobby snapshot for the join page (no login required)."""
    room = _load_room(code.upper())
    if not room:
        return jsonify({"status": "error", "message": "Room not found"}), 404
    if room["phase"] != "lobby":
        return jsonify({"status": "error", "message": "Auction already started"}), 410
    return jsonify(
        {
            "status": "ok",
            "code": room["code"],
            "taken": sorted(_taken_teams(room)),
            "players": [
                {"name": p["display_name"], "team": p.get("team")}
                for p in room["players"].values()
            ],
            "player_count": len(room["players"]),
        }
    )


@bp.route("/create", methods=["POST"])
def multi_create():
    name = (request.form.get("display_name") or "Host").strip()[:40]
    pid = _player_id()
    code = _new_code()
    room = _fresh_room(code, pid, name)
    _save_room(room)
    session["mp_room"] = code
    return redirect(url_for("multiplayer.multi_lobby", code=code))


@bp.route("/join", methods=["POST"])
def multi_join():
    code = (request.form.get("code") or "").strip().upper()
    name = (request.form.get("display_name") or "").strip()[:40]
    team = (request.form.get("team") or "").strip().upper()
    quick = request.form.get("quick") == "1"
    if not code:
        return redirect(url_for("multiplayer.multi_home"))
    room = _load_room(code)
    if not room:
        return render_template(
            "multi_join_room.html",
            code=code,
            room=None,
            error="Room not found. Check the code and try again.",
            lan_ip=_get_lan_ip(),
            ipl_teams=[],
            taken_teams=set(),
            suggested_name="Player",
            finish_team_only=False,
        )
    if room["phase"] != "lobby":
        return render_template(
            "multi_join_room.html",
            code=code,
            room=room,
            error="This auction already started. Ask the host for a new room.",
            lan_ip=_get_lan_ip(),
            ipl_teams=[],
            taken_teams=_taken_teams(room),
            suggested_name="Player",
            finish_team_only=False,
        )
    pid = _player_id()
    with _lock_for(code):
        room = _load_room(code)
        if not name:
            name = _suggested_guest_name(room)
        if pid not in room["players"]:
            room["players"][pid] = {
                "display_name": name,
                "team": None,
                "is_host": False,
            }
        else:
            room["players"][pid]["display_name"] = name
        if quick and not team:
            team = _first_free_team(room) or ""
        if team:
            if team not in _deps["franchises"]:
                import team_logos as tlogos
                return render_template(
                    "multi_join_room.html",
                    code=code,
                    room=room,
                    error="Pick a valid franchise.",
                    lan_ip=_get_lan_ip(),
                    ipl_teams=tlogos.IPL_TEAMS,
                    taken_teams=_taken_teams(room),
                    suggested_name=name,
                    finish_team_only=pid in room["players"],
                )
            if _team_taken(room, team, except_pid=pid):
                import team_logos as tlogos
                return render_template(
                    "multi_join_room.html",
                    code=code,
                    room=room,
                    error=f"{team} was just taken — pick another team.",
                    lan_ip=_get_lan_ip(),
                    ipl_teams=tlogos.IPL_TEAMS,
                    taken_teams=_taken_teams(room),
                    suggested_name=name,
                    finish_team_only=False,
                )
            room["players"][pid]["team"] = team
            _sync_cpu_teams(room)
        _save_room(room)
    session["mp_room"] = code
    if not team:
        return redirect(url_for("multiplayer.multi_join_page", code=code))
    return redirect(url_for("multiplayer.multi_lobby", code=code))


@bp.route("/room/<code>/lobby")
def multi_lobby(code):
    import team_logos as tlogos

    code = code.upper()
    _deps["ipl_teams_cache"] = tlogos.IPL_TEAMS
    room, pid, err = _require_room_member(code, redirect_guest=True)
    if err:
        if err[0] == "redirect_join":
            return redirect(url_for("multiplayer.multi_join_page", code=err[1]))
        return render_template(
            "multi_join_room.html",
            code=code,
            room=_load_room(code),
            error=err[0],
            lan_ip=_get_lan_ip(),
        ), err[1]
    _sync_cpu_teams(room)
    if not room["players"][pid].get("team"):
        return redirect(url_for("multiplayer.multi_join_page", code=code))
    taken = _taken_teams(room)
    join_url = _join_url_for_room(code)
    return render_template(
        "multi_lobby.html",
        room=room,
        view=_public_view(room, pid),
        pid=pid,
        ipl_teams=tlogos.IPL_TEAMS,
        taken_teams=taken,
        join_url=join_url,
        lan_ip=_get_lan_ip(),
    )


@bp.route("/room/<code>/pick-team", methods=["POST"])
def multi_pick_team(code):
    room, pid, err = _require_room_member(code)
    if err:
        return jsonify({"status": "error", "message": err[0]}), err[1]
    if room["phase"] != "lobby":
        return jsonify({"status": "error", "message": "Auction already started."}), 400
    payload = request.get_json(silent=True) or {}
    team = (request.form.get("team") or payload.get("team") or "")
    team = team.strip().upper()
    if team not in _deps["franchises"]:
        return jsonify({"status": "error", "message": "Invalid team."}), 400
    with _lock_for(code):
        room = _load_room(code)
        if _team_taken(room, team, except_pid=pid):
            return jsonify({"status": "error", "message": f"{team} is already taken."}), 409
        room["players"][pid]["team"] = team
        _sync_cpu_teams(room)
        _save_room(room)
    return jsonify({"status": "ok", "team": team})


@bp.route("/room/<code>/start", methods=["POST"])
def multi_start(code):
    room, pid, err = _require_room_member(code)
    if err:
        return jsonify({"status": "error", "message": err[0]}), err[1]
    if pid != room["host_id"]:
        return jsonify({"status": "error", "message": "Only the host can start."}), 403
    with _lock_for(code):
        room = _load_room(code)
        if _prune_incomplete_players(room):
            _save_room(room)
        _sync_cpu_teams(room)
        humans = _human_teams(room)
        can_start, reason = _start_readiness(room)
        if not can_start:
            return jsonify({"status": "error", "message": reason}), 400
        players = _load_auction_players(_deps["engine"])
        if not players:
            return jsonify(
                {"status": "error", "message": "No players in database to auction."}
            ), 500
        room["available_players"] = players
        room["total_player_pool"] = len(players)
        room["phase"] = "auction"
        room["auction_history"] = [
            f"System: Multiplayer auction started — {len(humans)} human(s), "
            f"{len(room['cpu_teams'])} CPU franchise(s)."
        ]
        try:
            outcome = _next_player(room)
        except Exception as exc:
            room["phase"] = "lobby"
            return jsonify(
                {"status": "error", "message": f"Could not load first player: {exc}"}
            ), 500
        if outcome == "finished":
            return jsonify(
                {"status": "error", "message": "Player pool is empty."}
            ), 500
        _save_room(room)
    return jsonify({"status": "ok", "redirect": url_for("multiplayer.multi_arena", code=code)})


@bp.route("/room/<code>/arena")
def multi_arena(code):
    import team_logos as tlogos

    room, pid, err = _require_room_member(code, redirect_guest=True)
    if err:
        if err[0] == "redirect_join":
            return redirect(url_for("multiplayer.multi_join_page", code=err[1]))
        return err[0], err[1]
    if room["phase"] == "lobby":
        return redirect(url_for("multiplayer.multi_lobby", code=code))
    _enrich_current_player(room)
    me = room["players"][pid]
    my_team = me.get("team") or "CSK"
    team_info = tlogos.TEAM_BY_CODE.get(my_team, {})
    view = _public_view(room, pid)
    return render_template(
        "multi_arena.html",
        room=room,
        view=view,
        state={
            "user_team": my_team,
            "user_budget": room["budgets"].get(my_team, 0),
            "current_player": room.get("current_player"),
            "current_bid": room.get("current_bid", 0),
            "current_bidder": room.get("current_bidder"),
            "current_status": room.get("current_status"),
            "auction_history": room.get("auction_history", []),
            "sold_players": room.get("sold_players", []),
            "available_players": room.get("available_players", []),
            "players_processed": room.get("players_processed", 0),
            "total_player_pool": room.get("total_player_pool", 0),
            "auction_season": room.get("auction_season"),
            "cpu_budgets": {
                t: room["budgets"][t] for t in room["cpu_teams"]
            },
        },
        user_team_logo=team_info.get("logo", ""),
        user_team_logo_fallback=team_info.get("fallback", ""),
        room_code=code.upper(),
        is_host=pid == room["host_id"],
    )


@bp.route("/room/<code>/poll")
def multi_poll(code):
    room, pid, err = _require_room_member(code)
    if err:
        return jsonify({"status": "error", "message": err[0]}), err[1]
    code = code.upper()
    changed = False
    with _lock_for(code):
        room = _load_room(code)
        if not room:
            return jsonify({"status": "error", "message": "Room not found"}), 404
        if room.get("phase") == "lobby" and _prune_incomplete_players(room):
            changed = True
        if room.get("phase") == "auction" and _tick_auction_clock(room):
            changed = True
        if changed:
            _save_room(room)
    return jsonify({"status": "ok", "view": _public_view(room, pid)})


@bp.route("/room/<code>/bid", methods=["POST"])
def multi_bid(code):
    room, pid, err = _require_room_member(code)
    if err:
        return jsonify({"status": "error", "message": err[0]}), err[1]
    my_team = room["players"][pid].get("team")
    if not my_team:
        return jsonify({"status": "error", "message": "No team assigned."}), 400
    with _lock_for(code):
        room = _load_room(code)
        if room.get("current_status") != "ongoing" or not room.get("current_player"):
            return jsonify({"status": "error", "message": "No active lot."}), 400
        if room["current_bidder"] == my_team:
            return jsonify({"status": "error", "message": "You already lead the bid."}), 400
        if my_team in room.get("passed_teams", []):
            return jsonify({"status": "error", "message": "You passed on this player."}), 400
        if room["current_bidder"] == "Auctioneer":
            new_bid = ipl.next_bid_cr(room["current_bid"], opening=True)
        else:
            new_bid = ipl.next_bid_cr(room["current_bid"], opening=False)
        base = float((room.get("current_player") or {}).get("base_price", 0) or 0)
        if not ipl.is_valid_bid_cr(base, new_bid):
            return jsonify({"status": "error", "message": "Invalid IPL bid increment."}), 400
        ok, reason = ipl.can_team_bid(room, my_team, new_bid, room.get("current_player"))
        if not ok:
            return jsonify({"status": "error", "message": reason}), 400
        room["current_bid"] = new_bid
        room["current_bidder"] = my_team
        pname = room["players"][pid]["display_name"]
        room["auction_history"].append(f"{my_team} ({pname}): ₹{new_bid:.2f} Cr.")
        _reset_lot_timer(room)
        if random.random() < 0.55 and _cpu_turn(room):
            _reset_lot_timer(room)
        _save_room(room)
    next_bid = ipl.next_bid_cr(new_bid, opening=False)
    return jsonify(
        {
            "status": "ongoing",
            "current_bid": new_bid,
            "current_bidder": my_team,
            "next_bid_amount": next_bid,
            "view": _public_view(room, pid),
        }
    )


@bp.route("/room/<code>/pass", methods=["POST"])
def multi_pass(code):
    room, pid, err = _require_room_member(code)
    if err:
        return jsonify({"status": "error", "message": err[0]}), err[1]
    my_team = room["players"][pid].get("team")
    if not my_team:
        return jsonify({"status": "error", "message": "No team assigned."}), 400
    with _lock_for(code):
        room = _load_room(code)
        if not room.get("current_player"):
            return jsonify({"status": "error", "message": "No active lot.", "action": "reload"})
        if room.get("current_status") != "ongoing":
            return jsonify({"status": "error", "message": "Lot already closed."}), 400
        leader = room.get("current_bidder", "Auctioneer")
        if leader == my_team:
            result = _finalize_sale(room, leader, room["current_bid"], "Sold")
            room["auction_history"].append(f"Auctioneer: {leader} claims the lot.")
            _schedule_auto_next(room)
            _save_room(room)
            return jsonify({**result, "view": _public_view(room, pid)})
        passed = set(room.get("passed_teams", []))
        passed.add(my_team)
        room["passed_teams"] = list(passed)
        pname = room["players"][pid]["display_name"]
        room["auction_history"].append(f"{my_team} ({pname}): Out.")
        _save_room(room)
    return jsonify({"status": "ongoing", "view": _public_view(room, pid)})


@bp.route("/room/<code>/next", methods=["POST"])
def multi_next(code):
    room, pid, err = _require_room_member(code)
    if err:
        return jsonify({"status": "error", "message": err[0]}), err[1]
    with _lock_for(code):
        room = _load_room(code)
        if room.get("current_status") == "ongoing":
            return jsonify({"status": "error", "message": "Finish the current lot first."}), 400
        room.pop("auto_next_at", None)
        outcome = _next_player(room)
        _save_room(room)
    if outcome == "finished":
        return jsonify({"status": "finished", "view": _public_view(room, pid)})
    return jsonify({"status": "ok", "view": _public_view(room, pid), "reload": True})
