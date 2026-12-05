"""
Optional Ollama backup for IPL auction price realism (local llama3 via Ollama).

Primary path remains ML + thesis DB. When Ollama is reachable, a short prompt
returns a Crore estimate blended into the final price (typically 22% weight).
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, Optional, Tuple

import requests

OLLAMA_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "llama3")
OLLAMA_BACKUP = os.environ.get("OLLAMA_BACKUP", "1") == "1"
OLLAMA_BLEND_WEIGHT = float(os.environ.get("OLLAMA_BLEND_WEIGHT", "0.22"))
OLLAMA_MAX_DELTA = float(os.environ.get("OLLAMA_MAX_DELTA", "0.38"))
OLLAMA_TIMEOUT_SEC = int(os.environ.get("OLLAMA_TIMEOUT_SEC", "45"))

try:
    import ollama as _ollama_sdk  # type: ignore

    OLLAMA_SDK = True
except ImportError:
    _ollama_sdk = None
    OLLAMA_SDK = False


def backup_enabled() -> bool:
    return OLLAMA_BACKUP


def get_ollama_status() -> Dict[str, Any]:
    try:
        response = requests.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=2)
        if response.status_code != 200:
            return {
                "running": False,
                "model_available": False,
                "message": "Ollama service not reachable.",
            }
        payload = response.json() if response.content else {}
        models = [m.get("name", "") for m in payload.get("models", [])]
        model_ready = any(name.split(":")[0] == OLLAMA_MODEL.split(":")[0] for name in models) or any(
            name.startswith(OLLAMA_MODEL) for name in models
        )
        if model_ready:
            return {
                "running": True,
                "model_available": True,
                "message": f"{OLLAMA_MODEL} is ready.",
                "sdk": OLLAMA_SDK,
            }
        return {
            "running": True,
            "model_available": False,
            "message": f"Ollama running but '{OLLAMA_MODEL}' not found. Run: ollama pull {OLLAMA_MODEL}",
            "sdk": OLLAMA_SDK,
        }
    except Exception as exc:
        return {
            "running": False,
            "model_available": False,
            "message": f"Ollama offline ({exc}). Start Ollama for backup realism.",
            "sdk": OLLAMA_SDK,
        }


def run_ollama_prompt(prompt: str, timeout_sec: Optional[int] = None) -> Dict[str, Any]:
    timeout = timeout_sec or OLLAMA_TIMEOUT_SEC
    if OLLAMA_SDK and _ollama_sdk is not None:
        try:
            response = _ollama_sdk.chat(
                model=OLLAMA_MODEL,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You are an IPL auction analyst. Use realistic mega-auction "
                            "Crore ranges. Reply exactly as instructed."
                        ),
                    },
                    {"role": "user", "content": prompt},
                ],
                options={"temperature": 0.2, "num_predict": 400},
            )
            text_out = response.get("message", {}).get("content")
            if text_out:
                return {"ok": True, "text": text_out, "error": None}
        except Exception as exc:
            sdk_error = str(exc)
    else:
        sdk_error = "ollama package not installed (HTTP fallback used)."

    try:
        payload = {
            "model": OLLAMA_MODEL,
            "messages": [
                {
                    "role": "system",
                    "content": "You are an IPL auction analyst. Be realistic in Crores.",
                },
                {"role": "user", "content": prompt},
            ],
            "stream": False,
        }
        response = requests.post(
            f"{OLLAMA_BASE_URL}/api/chat", json=payload, timeout=timeout
        )
        if response.status_code == 200:
            text_out = response.json().get("message", {}).get("content")
            if text_out:
                return {"ok": True, "text": text_out, "error": None}
        return {"ok": False, "text": None, "error": f"HTTP {response.status_code}"}
    except Exception as exc:
        return {"ok": False, "text": None, "error": f"{sdk_error} | {exc}"}


def parse_price_cr(text: str) -> Optional[float]:
    if not text:
        return None
    cleaned = text.strip()
    if "```" in cleaned:
        for block in cleaned.split("```"):
            block = block.strip()
            if block.startswith("json"):
                block = block[4:].strip()
            if block.startswith("{"):
                cleaned = block
                break
    try:
        obj = json.loads(cleaned)
        if isinstance(obj, dict):
            for key in ("likely_price_cr", "likely_cr", "price_cr", "likely_price"):
                if key in obj and obj[key] is not None:
                    return float(obj[key])
    except json.JSONDecodeError:
        pass
    patterns = [
        r'"likely_price_cr"\s*:\s*([0-9]+(?:\.[0-9]+)?)',
        r"likely[_\s]*price[_\s]*(?:cr)?[\"']?\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)",
        r"₹?\s*([0-9]+(?:\.[0-9]+)?)\s*Cr",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            try:
                val = float(m.group(1))
                if 0.05 <= val <= 30.0:
                    return val
            except ValueError:
                continue
    return None


def estimate_auction_price_cr(
    player_name: str,
    data: Dict[str, Any],
    role: str,
    ml_baseline_cr: float,
    perf_index: float,
    prev_market_cr: float,
    bat_style: str = "RHB",
    bowl_style: str = "N/A",
    age: int = 25,
) -> Tuple[Optional[float], Optional[str], Optional[str]]:
    """Return (price_cr, one_line_reason, error)."""
    prev_txt = f"{prev_market_cr:.2f} Cr" if prev_market_cr > 0 else "unknown"
    value_idx = data.get("value_index")
    if value_idx is None and "consistency" in data:
        try:
            from player_valuation import thesis_value_index

            value_idx = thesis_value_index(data["consistency"])
        except Exception:
            value_idx = "n/a"

    prompt = f"""Return ONLY one JSON object (no markdown):
{{"likely_price_cr": number, "one_line_reason": "short text"}}

Player: {player_name}
Role: {role} | {bat_style} bat / {bowl_style} bowl | Age {age}
IPL: {data.get('matches', 0)} matches, {data.get('runs', 0)} runs (SR {data.get('strike_rate', 0)}),
{data.get('wickets', 0)} wickets (Econ {data.get('economy', 0)})
Recent 3 seasons: {data.get('recent_runs', 0)} runs, {data.get('recent_wickets', 0)} wickets
Thesis value index: {value_idx}/100
ML thesis model baseline: {ml_baseline_cr:.2f} Cr
Performance index: {perf_index}/100
Last IPL auction: {prev_txt}

Rules:
- likely_price_cr should stay within ±35% of ML baseline unless clear elite form.
- Realistic IPL mega-auction Crores (most players 0.2–20 Cr; stars up to ~20 Cr).
"""
    outcome = run_ollama_prompt(prompt)
    if not outcome.get("ok"):
        return None, None, outcome.get("error")

    price = parse_price_cr(outcome["text"])
    reason = None
    try:
        obj = json.loads(
            outcome["text"].strip().split("```")[0]
            if "```" not in outcome["text"]
            else re.search(r"\{.*\}", outcome["text"], re.DOTALL).group(0)
        )
        reason = obj.get("one_line_reason")
    except Exception:
        reason = None
    if price is None:
        return None, reason, "Could not parse Ollama price JSON"
    return round(price, 2), reason, None


def blend_with_ml(ml_cr: float, ollama_cr: float) -> Tuple[float, bool]:
    """Blend Ollama into ML if within tolerance; else keep ML."""
    ml_cr = float(ml_cr or 0)
    ollama_cr = float(ollama_cr or 0)
    if ml_cr <= 0 or ollama_cr <= 0:
        return ml_cr, False
    ratio = abs(ollama_cr - ml_cr) / max(ml_cr, 0.01)
    if ratio > OLLAMA_MAX_DELTA:
        return ml_cr, False
    w = OLLAMA_BLEND_WEIGHT
    return round((1 - w) * ml_cr + w * ollama_cr, 2), True


def scout_note(
    player_name: str,
    data: Dict[str, Any],
    role: str,
    ml_cr: float,
    fair_range: Tuple[float, float],
) -> Tuple[Optional[str], Optional[str]]:
    """Short auction-room note (2–3 sentences)."""
    prompt = f"""In 2-3 sentences, explain IPL auction value for {player_name} ({role}).
Stats: {data.get('matches')}M, {data.get('runs')}R, {data.get('wickets')}W, recent {data.get('recent_runs')}R.
ML fair value {ml_cr:.2f} Cr; suggest bidding between {fair_range[0]:.2f}-{fair_range[1]:.2f} Cr.
Be specific and realistic. No bullet lists."""
    outcome = run_ollama_prompt(prompt, timeout_sec=35)
    if outcome.get("ok") and outcome.get("text"):
        return outcome["text"].strip()[:500], None
    return None, outcome.get("error")
