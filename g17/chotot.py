"""Read-only calls to Chợ Tốt's public ad API."""

import json
import threading
import time
import urllib.parse
import urllib.request

API = "https://gateway.chotot.com/v1/public/ad-listing"
HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://www.chotot.com/"}
TIMEOUT = 8
CACHE_SECONDS = 300
CACHE_SIZE = 2000
SIMILAR_SHOWN = 5
SEARCH_LIMIT = 50
PROVINCES = {"Tp Hồ Chí Minh": "TP.HCM"}

_cache = {}
_lock = threading.Lock()


def get_json(url, timeout=TIMEOUT):
    request = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def fetch_ad(list_id):
    """One ad as the API gives it: {"ad": {...}, "parameters": [...]}. Kept for 5 minutes."""
    with _lock:
        hit = _cache.get(list_id)
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    data = get_json(f"{API}/{int(list_id)}")
    with _lock:
        if len(_cache) >= CACHE_SIZE:
            _cache.clear()
        _cache[list_id] = (time.monotonic(), data)
    return data


def search_similar(ad, limit=SIMILAR_SHOWN):
    """Live ads with the same model, storage and condition. Same province first."""
    keys = [key for key in ("mobile_model", "mobile_capacity", "elt_condition")
            if ad.get(key) is not None]
    if "mobile_model" not in keys:
        return []
    query = {"cg": 5010, "st": "s", "limit": SEARCH_LIMIT, **{key: ad[key] for key in keys}}
    found = get_json(f"{API}?{urllib.parse.urlencode(query)}").get("ads", [])
    seen = {ad.get("list_id")}
    matches = []
    for other in found:
        list_id, price = other.get("list_id"), other.get("price")
        if (not isinstance(list_id, int) or list_id in seen
                or not isinstance(price, (int, float)) or price <= 0
                or any(other.get(key) != ad[key] for key in keys)):
            continue
        seen.add(list_id)
        matches.append(other)
    matches.sort(key=lambda other: other.get("region_name") != ad.get("region_name"))
    return [{"id": other["list_id"], "price": other["price"],
             "region": PROVINCES.get(other.get("region_name"), other.get("region_name") or ""),
             "image": other.get("image") or "",
             "url": f"https://www.chotot.com/{other['list_id']}.htm"}
            for other in matches[:limit]]
