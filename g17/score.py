"""Ad -> model inputs -> verdict, and where past ads for the same phone sit."""

import ast
import json
import logging
import re
import threading
from datetime import date as Date
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

import joblib
import pandas as pd
import streamlit.logger

# demo.* uses Streamlit's cache; outside `streamlit run` it warns on every import.
streamlit.logger.set_log_level(logging.ERROR)

from demo.similar import find_similar  # noqa: E402
from src.features.add_launch_age import add_launch_age  # noqa: E402

from . import chotot  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
MODEL_DIR = ROOT / "src" / "end2end"
CONFIG = json.loads((MODEL_DIR / "config.json").read_text(encoding="utf-8"))["final"]
MODELS = list(CONFIG["models"])
DEFAULT_MODEL = CONFIG["default_model"]
CUTOFFS = json.loads((ROOT / "data" / "cutoffs.json").read_text(encoding="utf-8"))
BARGAIN = float(CUTOFFS["hoi_neu_gap_duoi"])
OVER = float(CUTOFFS["ngao_neu_gap_tren"])
NODATA = {"status": "nodata"}
_predict_lock = threading.Lock()


def _read_patterns():
    """GIA (price text) and CO (the ten flags), taken from the training script as written."""
    tree = ast.parse((ROOT / "src" / "features" / "features.py").read_text(encoding="utf-8"))
    values = {node.targets[0].id: ast.literal_eval(node.value) for node in tree.body
              if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
              and node.targets[0].id in ("GIA", "CO")}
    return values["GIA"], values["CO"]


PRICE_TEXT, FLAG_PATTERNS = _read_patterns()


def today():
    return datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")).date().isoformat()


def check_settings(model, date):
    """Fill in the defaults. Raise ValueError for an unknown model or a bad date."""
    model = model or DEFAULT_MODEL
    date = date or today()
    if model not in MODELS:
        raise ValueError("unknown model")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        raise ValueError("date must be YYYY-MM-DD")
    Date.fromisoformat(date)
    return model, date


def phone_from_ad(data):
    """The model's inputs for one live ad."""
    ad = data["ad"]
    params = {item["id"]: item.get("value") for item in data.get("parameters", [])}
    text = f"{ad.get('subject') or ''} . {ad.get('body') or ''}".lower()
    text = re.sub(PRICE_TEXT, " ", text)
    pin = re.search(r"pin\s*(?:còn|zin|đang|hiện tại|hiện|:|sức khỏe|sức khoẻ)?\s*(\d{2,3})\s*%?(?!\d)",
                    text)
    storage = re.match(r"(\d+) *(GB|TB)", params.get("mobile_capacity") or "")
    return {
        "hang": params.get("mobile_brand") or "unknown",
        "dong_may": params.get("mobile_model") or "unknown",
        "tinh_trang": params.get("elt_condition") or "unknown",
        "tinh": ad.get("region_name") or "unknown",
        "so_anh": ad.get("number_of_images") or 0,
        "so_tin_da_ban_cua_nguoi_ban": ad.get("sold_ads") or 0,
        "dung_luong_gb": float(storage[1]) * (1024 if storage[2] == "TB" else 1)
        if storage else float("nan"),
        "pin_pct": float(pin[1]) if pin and 50 <= int(pin[1]) <= 100 else float("nan"),
        **{name: int(bool(re.search(pattern, text))) for name, pattern in FLAG_PATTERNS.items()},
    }


@lru_cache(maxsize=None)
def load_model(name):
    return joblib.load(MODEL_DIR / CONFIG["models"][name])


def predict_price(phone, date, model_name):
    """Same steps as src/end2end/predict.py, but the model stays in memory."""
    with _predict_lock:
        model = load_model(model_name)
        details = pd.DataFrame([phone])
        details["dong_may"] = details["dong_may"].astype("string")
        details = add_launch_age(details, date=Date.fromisoformat(date),
                                 dates_file=MODEL_DIR / CONFIG["launch_dates_file"])
        return float(model.predict(details[model.feature_names_in_])[0])


def verdict(price, predicted):
    """(bargain | fair | over, gap). The gap is price / predicted - 1."""
    gap = round(price / predicted - 1, 9)  # 0.8 x predicted must count as -20%
    return "bargain" if gap <= BARGAIN else "over" if gap >= OVER else "fair", gap


def shares(prices, low, high):
    """Share (%) of past first asking prices below, between and above the two limits."""
    total = len(prices)
    if not total:
        return {"bargain": 0, "fair": 0, "over": 0}
    bargain = sum(price <= low for price in prices)
    over = sum(price >= high for price in prices)
    return {name: round(100 * count / total)
            for name, count in [("bargain", bargain), ("fair", total - bargain - over),
                                ("over", over)]}


def _score(list_id, model, date, fetch):
    """(result, phone, ad). phone and ad are None when there is nothing to judge."""
    data = fetch(str(list_id))
    phone = phone_from_ad(data)
    name = phone["dong_may"].strip().casefold()
    price = data["ad"].get("price")
    if name in ("unknown", "", "dòng khác") or not isinstance(price, (int, float)) or price <= 0:
        return dict(NODATA), None, None
    predicted = predict_price(phone, date, model)
    label, gap = verdict(price, predicted)
    result = {"status": "ok", "verdict": label, "gap_pct": round(gap * 100),
              "predicted": round(predicted), "price": int(price)}
    return result, phone, data["ad"]


def score_ad(list_id, model, date, fetch=None):
    try:
        return _score(list_id, model, date, fetch or chotot.fetch_ad)[0]
    except Exception as error:  # one broken ad must not fail the others
        print(f"ad {list_id}: {type(error).__name__}", flush=True)
        return dict(NODATA)


def detail(list_id, model, date, fetch=None, search=None):
    """score_ad plus the fair range, the past ads' shares and live similar ads."""
    try:
        result, phone, ad = _score(list_id, model, date, fetch or chotot.fetch_ad)
        if result["status"] != "ok":
            return result
        predicted = predict_price(phone, date, model)
        low, high = predicted * (1 + BARGAIN), predicted * (1 + OVER)
        past = find_similar(phone)[0]
        posted = past["thoi_gian_dang"].dropna()
        result.update(low=round(low), high=round(high), count=len(past),
                      days=int((posted.max() - posted.min()).days) if len(posted) else 0,
                      shares=shares(past["gia_ban_dau"].dropna().tolist(), low, high))
    except Exception as error:
        print(f"ad {list_id}: {type(error).__name__}", flush=True)
        return dict(NODATA)
    try:
        result["similar"] = (search or chotot.search_similar)(ad)
    except Exception as error:  # the verdict still stands without the live list
        print(f"similar ads for {list_id}: {type(error).__name__}", flush=True)
        result["similar"] = []
    return result


def warm_up():
    """Load the models and past ads now, so the first page is quick."""
    for name in MODELS:
        load_model(name)
    find_similar({"hang": "Apple", "dong_may": "iPhone 11", "tinh_trang": "unknown",
                  "tinh": "unknown", "dung_luong_gb": 64.0, "pin_pct": float("nan")})
