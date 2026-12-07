"""关注池管理：watchlist.json（自选 + 持仓）。每次读最新文件，支持热加载。"""
import json
import logging
import os

log = logging.getLogger(__name__)
DEFAULT_PATH = "data/watchlist.json"


def load(path: str = DEFAULT_PATH) -> dict:
    if not os.path.exists(path):
        return {"watch": [], "holdings": []}
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        d.setdefault("watch", [])
        d.setdefault("holdings", [])
        return d
    except Exception as e:
        log.warning("watchlist 读取失败(可能格式错误): %s", e)
        return {"watch": [], "holdings": []}


def save(d: dict, path: str = DEFAULT_PATH):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)


def add_watch(code, path=DEFAULT_PATH):
    d = load(path)
    code = str(code)
    if code not in d["watch"]:
        d["watch"].append(code)
    save(d, path)
    return d


def remove_watch(code, path=DEFAULT_PATH):
    d = load(path)
    d["watch"] = [c for c in d["watch"] if str(c) != str(code)]
    save(d, path)
    return d


def add_holding(code, name, shares, cost, path=DEFAULT_PATH):
    d = load(path)
    d["holdings"] = [h for h in d["holdings"] if str(h.get("code")) != str(code)]
    d["holdings"].append({"code": str(code), "name": name or "", "shares": shares, "cost": cost})
    save(d, path)
    return d


def remove_holding(code, path=DEFAULT_PATH):
    d = load(path)
    d["holdings"] = [h for h in d["holdings"] if str(h.get("code")) != str(code)]
    save(d, path)
    return d


def all_codes(path=DEFAULT_PATH) -> list:
    d = load(path)
    codes = set(str(c) for c in d["watch"])
    for h in d["holdings"]:
        if h.get("code"):
            codes.add(str(h["code"]))
    return list(codes)
