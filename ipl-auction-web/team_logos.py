"""
Reliable IPL franchise logo URLs (Wikimedia) + text fallback badges.
"""
from __future__ import annotations

from typing import Any, Dict, List

# Primary = SVG or stable PNG; fallback = raster thumb if SVG blocked
IPL_TEAMS: List[Dict[str, Any]] = [
    {
        "code": "CSK",
        "name": "Chennai Super Kings",
        "logo": "https://upload.wikimedia.org/wikipedia/en/2/2b/Chennai_Super_Kings_Logo.svg",
        "fallback": "https://upload.wikimedia.org/wikipedia/en/thumb/2/2b/Chennai_Super_Kings_Logo.svg/220px-Chennai_Super_Kings_Logo.svg.png",
    },
    {
        "code": "MI",
        "name": "Mumbai Indians",
        "logo": "https://upload.wikimedia.org/wikipedia/en/c/cd/Mumbai_Indians_Logo.svg",
        "fallback": "https://upload.wikimedia.org/wikipedia/en/thumb/c/cd/Mumbai_Indians_Logo.svg/220px-Mumbai_Indians_Logo.svg.png",
    },
    {
        "code": "RCB",
        "name": "Royal Challengers Bengaluru",
        "logo": "https://upload.wikimedia.org/wikipedia/en/2/2a/Royal_Challengers_Bangalore_2020.svg",
        "fallback": "https://upload.wikimedia.org/wikipedia/en/thumb/2/2a/Royal_Challengers_Bangalore_2020.svg/220px-Royal_Challengers_Bangalore_2020.svg.png",
    },
    {
        "code": "KKR",
        "name": "Kolkata Knight Riders",
        "logo": "https://upload.wikimedia.org/wikipedia/en/4/4c/Kolkata_Knight_Riders_Logo.svg",
        "fallback": "https://upload.wikimedia.org/wikipedia/en/thumb/4/4c/Kolkata_Knight_Riders_Logo.svg/220px-Kolkata_Knight_Riders_Logo.svg.png",
    },
    {
        "code": "SRH",
        "name": "Sunrisers Hyderabad",
        "logo": "https://upload.wikimedia.org/wikipedia/en/8/81/Sunrisers_Hyderabad.svg",
        "fallback": "https://upload.wikimedia.org/wikipedia/en/thumb/8/81/Sunrisers_Hyderabad.svg/220px-Sunrisers_Hyderabad.svg.png",
    },
    {
        "code": "GT",
        "name": "Gujarat Titans",
        "logo": "https://upload.wikimedia.org/wikipedia/en/0/09/Gujarat_Titans_Logo.svg",
        "fallback": "https://upload.wikimedia.org/wikipedia/en/thumb/0/09/Gujarat_Titans_Logo.svg/220px-Gujarat_Titans_Logo.svg.png",
    },
    {
        "code": "DC",
        "name": "Delhi Capitals",
        "logo": "https://upload.wikimedia.org/wikipedia/en/2/2f/Delhi_Capitals_Logo.svg",
        "fallback": "https://upload.wikimedia.org/wikipedia/en/thumb/2/2f/Delhi_Capitals_Logo.svg/220px-Delhi_Capitals_Logo.svg.png",
    },
    {
        "code": "RR",
        "name": "Rajasthan Royals",
        "logo": "https://upload.wikimedia.org/wikipedia/en/d/d4/Rajasthan_Royals_Logo.svg",
        "fallback": "https://upload.wikimedia.org/wikipedia/en/thumb/d/d4/Rajasthan_Royals_Logo.svg/220px-Rajasthan_Royals_Logo.svg.png",
    },
    {
        "code": "PBKS",
        "name": "Punjab Kings",
        "logo": "https://upload.wikimedia.org/wikipedia/en/d/d4/Punjab_Kings_Logo.svg",
        "fallback": "https://upload.wikimedia.org/wikipedia/en/thumb/d/d4/Punjab_Kings_Logo.svg/220px-Punjab_Kings_Logo.svg.png",
    },
    {
        "code": "LSG",
        "name": "Lucknow Super Giants",
        "logo": "https://upload.wikimedia.org/wikipedia/en/a/a9/Lucknow_Super_Giants_IPL_Logo.svg",
        "fallback": "https://upload.wikimedia.org/wikipedia/en/thumb/a/a9/Lucknow_Super_Giants_IPL_Logo.svg/220px-Lucknow_Super_Giants_IPL_Logo.svg.png",
    },
]

TEAM_BY_CODE: Dict[str, Dict[str, Any]] = {t["code"]: t for t in IPL_TEAMS}


def team_logo_img_tag(code: str, *, css_class: str = "", alt: str = "") -> Dict[str, str]:
    """Attrs for template img tags."""
    t = TEAM_BY_CODE.get(code, {})
    return {
        "src": t.get("logo", ""),
        "fallback": t.get("fallback", ""),
        "alt": alt or t.get("name", code),
        "class": css_class,
    }
