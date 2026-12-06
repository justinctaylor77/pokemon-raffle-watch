#!/usr/bin/env python3
"""Pokémon Raffle Watch checker (v2: all in-print sets, all languages).

Reads public pages only (no sign-in, no buying, no raffle entry). Writes
docs/data/status.json + docs/data/items.json and sends ntfy.sh push alerts,
but only for the sets listed in config "alert_sets" (plus raffle/drawing changes).
Standard library only.
"""
import concurrent.futures as cf
import datetime as dt
import gzip
import hashlib
import html
import json
import os
import re
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(ROOT, "config", "products.json")
DATA_DIR = os.path.join(ROOT, "docs", "data")
STATUS_PATH = os.path.join(DATA_DIR, "status.json")
ITEMS_PATH = os.path.join(DATA_DIR, "items.json")
HISTORY_LIMIT = 300
TIMEOUT = 30
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
BROWSER_HEADERS = {"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                   "Accept-Language": "en-US,en;q=0.9", "Accept-Encoding": "gzip"}


def now_iso():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def norm(s):
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.replace("\u2013", "-").replace("\u2014", "-").replace("\u2019", "'")
    return " " + re.sub(r"\s+", " ", s.lower()) + " "


def has_term(text, term):
    t = norm(term).strip()
    return re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", text) is not None


def fetch(url, headers=None, want_final=False):
    req = urllib.request.Request(url, headers=headers or BROWSER_HEADERS)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        raw = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
        text = raw.decode("utf-8", "replace")
        return (text, r.geturl(), r.status) if want_final else text


_pace_lock = threading.Lock()
_last_req = [0.0]
PACE_SECONDS = float(os.environ.get("SHOP_PACE_SECONDS", "0.5"))


class RateLimited(Exception):
    pass


def fetch_json(url, paced=False):
    """GET JSON. paced=True spaces requests out and backs off on HTTP 429 (Shopify rate limits)."""
    hdrs = {"User-Agent": UA, "Accept": "application/json", "Accept-Encoding": "gzip"}
    delays = [4, 12]
    for attempt in range(len(delays) + 1):
        if paced:
            with _pace_lock:
                wait = _last_req[0] + PACE_SECONDS - time.time()
                if wait > 0:
                    time.sleep(wait)
                _last_req[0] = time.time()
        try:
            return json.loads(fetch(url, hdrs))
        except urllib.error.HTTPError as e:
            if e.code in (429, 430, 503):
                if attempt < len(delays):
                    time.sleep(delays[attempt])
                    continue
                raise RateLimited(f"HTTP {e.code} after retries")
            raise


def alert_set_objs(cfg):
    by = {s["id"]: s for s in cfg["sets"]}
    return [by[a["set"]] for a in cfg.get("alert_sets", []) if a["set"] in by]


# ---------------------------------------------------------------- classification

SINGLE_RE = re.compile(r"(\b\d{1,3}\s*/\s*\d{1,3}\b|#\s?\d{1,3}\b|\b(near mint|lightly played|moderately played|heavily played|damaged|holofoil|reverse holo|illustration rare|full art|secret rare|ultra rare|double rare|supporter)\b)")

# (type, display group, all-of terms, any-of terms)
TYPES = [
    ("Pokémon Center ETB", "Elite Trainer Boxes", ["pokemon center", "elite trainer"], None),
    ("Elite Trainer Box", "Elite Trainer Boxes", None, ["elite trainer", "etb", "premium trainer box"]),
    ("Ultra-Premium Collection", "Premium & Special Collections", None, ["ultra premium", "ultra-premium", "upc"]),
    ("Booster Box Case", "Booster Boxes", None, ["booster box case", "display case", "case of 6"]),
    ("Booster Box", "Booster Boxes", None, ["booster box", "booster display", "display box", "booster boxes", "jumbo booster", "slim booster box", "deluxe booster box"]),
    ("Booster Bundle", "Booster Bundles", ["booster bundle"], None),
    ("Build & Battle", "Decks & Kits", None, ["build & battle", "build and battle", "build battle"]),
    ("Deck", "Decks & Kits", None, ["battle deck", "starter deck", "deck set", "starter set", "start deck", "league battle deck", "deck build box"]),
    ("Blister", "Packs & Blisters", None, ["blister", "checklane"]),
    ("Booster Pack", "Packs & Blisters", None, ["sleeved booster", "booster pack", "booster packs", "slim booster pack", "pack art set"]),
    ("Mini Tin", "Tins", ["mini tin"], None),
    ("Tin", "Tins", None, ["tin", "tins"]),
    ("Binder Collection", "Collections & Boxes", ["binder"], None),
    ("Premium Collection", "Premium & Special Collections", None, ["premium collection", "special collection", "premium box", "super premium", "premium figure"]),
    ("Collection / Box", "Collections & Boxes", None, ["collection", "ex box", "gift box", "v box", "box set", "illustration collection", "knock out", "knockout"]),
    ("Booster Pack", "Packs & Blisters", None, ["pack", "booster"]),
]
GROUP_ORDER = ["Elite Trainer Boxes", "Booster Boxes", "Booster Bundles", "Packs & Blisters", "Tins",
               "Collections & Boxes", "Premium & Special Collections", "Decks & Kits"]


def product_type(t):
    for name, group, all_of, any_of in TYPES:
        if all_of and not all(has_term(t, x) for x in all_of):
            continue
        if any_of and not any(has_term(t, x) for x in any_of):
            continue
        return name, group
    return None, None


def detect_lang(t):
    if any(has_term(t, k) for k in ["chinese", "s-chinese", "t-chinese", "simplified", "traditional", "cn", "151c", "s chinese", "t chinese"]) \
            or re.search(r"\b(csv\d|cbb\d|cs\d[a-z]?|dsvs)\b", t):
        variant = "Traditional" if any(has_term(t, k) for k in ["traditional", "t-chinese", "t chinese"]) else "Simplified"
        return "zh", variant
    if any(has_term(t, k) for k in ["korean", "kr", "korea"]):
        return "ko", None
    if any(has_term(t, k) for k in ["japanese", "jp", "japan", "jpn"]):
        return "ja", None
    return "en", None


def match_set(t, lang, cfg):
    for s in cfg["sets"]:
        langs = s.get("languages")
        if langs and lang not in langs:
            continue
        if any(has_term(t, a) for a in s["aliases"]):
            return s["id"]
    return None


def msrp_for(ptype, set_id, cfg):
    for row in cfg["msrp_reference"]:
        if row["type"] == ptype:
            return row.get("line_overrides", {}).get(set_id, row.get("msrp"))
    return None


def img_url(u):
    if not u:
        return None
    if "cdn.shopify.com" in u:
        return u + ("&" if "?" in u else "?") + "width=240"
    return u


def classify(product, shop, cfg):
    title = product.get("title", "")
    t = norm(title)
    ctx = norm(" ".join([title, product.get("product_type") or "", product.get("vendor") or "",
                         " ".join(product.get("tags") or []) if isinstance(product.get("tags"), list) else str(product.get("tags") or "")]))
    if not has_term(ctx, "pokemon"):
        return None
    for w in cfg["exclude_words"]:
        if norm(w).strip() and norm(w).strip() in t:
            return None
    m = re.search(r"([a-z']+) exclusive", t)
    if m and m.group(1) not in ("center", "pokemon"):
        return None  # resale of big-box-store exclusives: out of scope
    if re.search(r"\s-\s\d{1,3}\s\(", t) or ("classic collection" in t and not any(k in t for k in (" pack", " box", "booster"))):
        return None
    if SINGLE_RE.search(t) and not any(k in t for k in ("elite trainer", "booster", "collection box", "blister")):
        return None
    lang, variant = detect_lang(t)
    if lang == "en":  # no language word: use hints such as Japanese-only product names
        for hl, words in cfg.get("lang_hints", {}).items():
            if any(has_term(t, w) for w in words):
                lang, variant = hl, ("Simplified" if hl == "zh" else None)
                break
    set_id = match_set(t, lang, cfg)
    if not set_id:
        # Japanese-only set names without a language word are Japanese products
        for s in cfg["sets"]:
            if s.get("languages") and "en" not in s["languages"] and any(has_term(t, a) for a in s["aliases"]):
                lang, set_id = s.get("default_lang", "ja"), s["id"]
                if lang == "zh":
                    variant = "Simplified"
                break
    if not set_id:
        return None
    ptype, group = product_type(t)
    if not ptype:
        return None
    return {"lang": lang, "zh_variant": variant, "set": set_id, "type": ptype, "group": group}


def items_from_product(shop, p, cfg):
    c = classify(p, shop, cfg)
    if not c:
        return []
    url = f"https://{shop['domain']}/products/{p['handle']}"
    variants = p.get("variants") or []
    multi = len(variants) > 1
    imgs = p.get("images") or []
    image = img_url(imgs[0].get("src") if imgs and isinstance(imgs[0], dict) else (imgs[0] if imgs else p.get("image")))
    msrp = msrp_for(c["type"], c["set"], cfg) if c["lang"] == "en" else None
    out = []
    for v in variants:
        vt = (v.get("title") or "").strip()
        if vt.lower() == "default title":
            vt = ""
        if SINGLE_RE.search(norm(vt)) or "(nm)" in vt.lower() or "sealed)" in vt.lower():
            continue
        try:
            price = float(v.get("price") or 0)
        except ValueError:
            continue
        if isinstance(v.get("price"), int):  # .js endpoint gives cents
            price = price / 100.0
        if price <= 0:
            continue
        tier = "unknown"
        if msrp:
            tier = "near_msrp" if price <= msrp * cfg.get("near_msrp_tolerance", 1.2) else "markup"
        it = {
            "id": f"{shop['id']}:{p['handle']}:{v.get('id') if multi else 0}",
            "set": c["set"], "lang": c["lang"], "type": c["type"], "group": c["group"],
            "shop": shop["id"], "shop_name": shop["name"], "region": shop.get("region", "Online shop"),
            "title": p["title"] + (f" — {vt}" if multi and vt else ""),
            "url": url + (f"?variant={v['id']}" if multi and v.get("id") else ""),
            "img": image, "price": round(price, 2), "available": bool(v.get("available")),
            "preorder": "preorder" in norm(p["title"]) or "pre-order" in norm(p["title"]),
            "msrp": msrp, "tier": tier,
        }
        if c["zh_variant"]:
            it["zh"] = c["zh_variant"]
        out.append(it)
    return out


def scan_shop(shop, cfg, deadline):
    """Read a shop's public catalog (/products.json pages). Returns (items, status, detail)."""
    cols = cfg.get("shop_collections", {}).get(shop["id"])
    bases = [f"https://{shop['domain']}/collections/{c}/products.json" for c in cols] if cols else [f"https://{shop['domain']}/products.json"]
    items, pages, err = [], 0, None
    for base in bases:
        for pg in range(1, cfg.get("max_pages_per_shop", 32) + 1):
            if time.time() > deadline:
                err = "time budget reached"
                break
            try:
                d = fetch_json(f"{base}?limit=250&page={pg}", paced=True)
            except RateLimited as e:
                err = f"rate-limited ({e})"
                break
            except Exception as e:
                err = str(e)[:80]
                break
            prods = d.get("products") or []
            pages += 1
            for p in prods:
                items += items_from_product(shop, p, cfg)
            if not prods:
                break
        if err:
            break
    status = "ok" if not err else ("partial" if items else "failed")
    detail = f"{len(items)} listings from {pages} catalog page(s)" + (f"; {err}" if err else "")
    return items, status, detail


# ---------------------------------------------------------------- raffles

FORM_RE = re.compile(r"https?://(?:docs\.google\.com/forms/[^\s\"'<>\\]+|forms\.gle/[A-Za-z0-9]+)")


def form_key(url):
    m = re.search(r"/forms/d/(?:e/)?([A-Za-z0-9_-]+)", url)
    return m.group(1) if m else url


def check_form(url, cfg):
    text, final, _ = fetch(url, want_final=True)
    title = ""
    m = re.search(r"<title>(.*?)</title>", text, re.S)
    if m:
        title = html.unescape(m.group(1)).strip()
    desc = ""
    state = "unknown"
    if "closedform" in final or "no longer accepting responses" in text:
        state = "closed"
    else:
        m = re.search(r"FB_PUBLIC_LOAD_DATA_\s*=\s*(.*?);\s*</script>", text, re.S)
        if m:
            state = "open"
            try:
                d = json.loads(m.group(1))
                desc = d[1][0] or ""
                title = d[1][8] or d[3] or title
            except Exception:
                pass
    blob = norm(title + " " + desc)
    lines = [s["id"] for s in alert_set_objs(cfg) if any(has_term(blob, a) for a in s["aliases"])]
    is_pokemon = has_term(blob, "pokemon")
    return {
        "id": "form:" + form_key(final if "/forms/" in final else url),
        "title": title or "Google Form",
        "url": re.sub(r"/(closedform|formResponse)(\?.*)?$", "/viewform", final) if "/forms/" in final else url,
        "state": state,
        "lines": lines,
        "pokemon": is_pokemon,
        "description": desc[:600],
    }


def check_raffles(cfg):
    raffles, sources = [], []
    found = {}
    for site in cfg.get("raffle_pages", []):
        for page in site["pages"]:
            try:
                text = fetch(page)
                links = set(html.unescape(x).rstrip(".,)") for x in FORM_RE.findall(text.replace("\\/", "/")))
                for l in links:
                    found.setdefault(l, (site, page))
                sources.append({"id": "raffle:" + page, "name": f"{site['name']} page", "url": page, "ok": True,
                                "detail": f"{len(links)} form link(s) on page"})
            except Exception as e:
                sources.append({"id": "raffle:" + page, "name": f"{site['name']} page", "url": page, "ok": False,
                                "detail": f"could not load ({str(e)[:80]})"})
    sites = {s["id"]: s for s in cfg.get("raffle_pages", [])}
    for pf in cfg.get("pinned_forms", []):
        site = sites.get(pf["shop"], {"id": pf["shop"], "name": pf["shop"]})
        found.setdefault(pf["url"], (site, None))
    seen = set()
    for url, (site, page) in found.items():
        try:
            f = check_form(url, cfg)
        except Exception as e:
            f = {"id": "form:" + form_key(url), "title": "Google Form", "url": url, "state": "unknown",
                 "lines": [], "pokemon": False, "description": "", "error": str(e)[:80]}
        if f["id"] in seen:
            continue
        seen.add(f["id"])
        if not f["lines"] and not f["pokemon"] and f["state"] != "unknown":
            continue  # not a Pokémon raffle (e.g. Lorcana / MTG)
        f.update({"shop": site["id"], "shop_name": site["name"], "region": site.get("region", ""),
                  "found_on": page, "on_page_now": page is not None})
        raffles.append(f)
    return raffles, sources


# ---------------------------------------------------------------- drawings

def all_strings(o, out):
    if isinstance(o, dict):
        for v in o.values():
            all_strings(v, out)
    elif isinstance(o, list):
        for v in o:
            all_strings(v, out)
    elif isinstance(o, str):
        out.append(o)
    return out


def check_drawing(dp, cfg):
    base = {"id": dp["id"], "name": dp["name"], "url": dp["url"]}
    try:
        text, final, status = fetch(dp["url"], want_final=True)
    except urllib.error.HTTPError as e:
        return {**base, "state": "blocked", "detail": f"site refused the automated check (HTTP {e.code}) — open the link to check"}
    except Exception as e:
        return {**base, "state": "blocked", "detail": f"couldn't check automatically ({str(e)[:60]}) — open the link"}
    low = text.lower()
    if any(k in low for k in ["_incapsula_resource", "robot or human", "px-captcha", "are you a human", "access denied"]):
        return {**base, "state": "blocked", "detail": "bot protection blocked the automated check — open the link to check"}
    if dp["kind"] == "walmart":
        m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', text, re.S)
        if not m:
            return {**base, "state": "blocked", "detail": "page didn't return readable data — open the link to check"}
        strings = all_strings(json.loads(m.group(1)), [])
        blob = norm(" ".join(s for s in strings if len(s) < 400))
        hits = [s["name"] for s in alert_set_objs(cfg) if any(has_term(blob, a) for a in s["aliases"]) and not has_term(blob, "japanese")]
        if hits:
            return {**base, "state": "possible", "lines": hits,
                    "detail": "page mentions " + ", ".join(hits) + " — open it (signed-in Walmart app) to confirm and enter yourself"}
        return {**base, "state": "none", "detail": "no drawing for your 3 sets on the page"}
    if dp["kind"] == "pokemoncenter":
        if "add to cart" in low and "out of stock" not in low:
            return {**base, "state": "possible", "detail": "page may show Add to Cart — open it to confirm"}
        return {**base, "state": "none", "detail": "no purchase option seen (invite-only)"}
    return {**base, "state": "unknown", "detail": ""}


# ---------------------------------------------------------------- diff + alerts

def money(x):
    return f"${x:,.2f}" if x is not None else "?"


def diff(prev, prev_items, cur, items, cfg):
    """Change events. Item changes only for config alert_sets; raffles/drawings always."""
    if not prev:
        return []
    names = {s["id"]: s["name"] for s in cfg["sets"]}
    watch = {(a["set"], a.get("lang", "en")) for a in cfg.get("alert_sets", [])}
    ev = []
    ok_shops = {s["id"].split(":", 1)[1] for s in cur["sources"] if s["id"].startswith("shop:") and s.get("status") == "ok"}
    pi = {i["id"]: i for i in prev_items if (i["set"], i["lang"]) in watch}
    ci = {i["id"]: i for i in items if (i["set"], i["lang"]) in watch}
    for k, i in ci.items():
        if i.get("stale"):
            continue
        p = pi.get(k)
        tag = "near MSRP" if i["tier"] == "near_msrp" else ("above MSRP" if i["tier"] == "markup" else "MSRP n/a")
        base = {"set": i["set"], "url": i["url"]}
        if p is None:
            if i["available"]:
                ev.append({**base, "kind": "new_listing", "alert": i["tier"] != "markup", "title": f"New: {i['title']}",
                           "text": f"{i['shop_name']} {money(i['price'])} ({tag}){' preorder' if i['preorder'] else ''}"})
            continue
        if i["available"] and not p["available"]:
            ev.append({**base, "kind": "back_in_stock", "alert": i["tier"] != "markup", "title": f"In stock: {i['title']}",
                       "text": f"{i['shop_name']} {money(i['price'])} ({tag})"})
        elif not i["available"] and p["available"]:
            ev.append({**base, "kind": "sold_out", "alert": False, "title": f"Sold out: {i['title']}",
                       "text": f"{i['shop_name']} (was {money(p['price'])})"})
        if abs(i["price"] - p["price"]) >= 0.5:
            drop = i["price"] < p["price"]
            big = drop and (p["price"] - i["price"]) / max(p["price"], 0.01) >= 0.05
            became_near = i["tier"] == "near_msrp" and p.get("tier") != "near_msrp"
            ev.append({**base, "kind": "price_change", "alert": bool(i["available"] and (big or became_near)),
                       "title": f"Price {'drop' if drop else 'up'}: {i['title']}",
                       "text": f"{i['shop_name']} {money(p['price'])} → {money(i['price'])} ({tag})"})
    for k, p in pi.items():
        if k not in ci and p["shop"] in ok_shops and p["available"]:
            ev.append({"set": p["set"], "url": p["url"], "kind": "removed", "alert": False,
                       "title": f"Listing gone: {p['title']}", "text": p["shop_name"]})
    pr = {r["id"]: r for r in prev.get("raffles", [])}
    for r in cur["raffles"]:
        p = pr.get(r["id"])
        lines = ", ".join(names.get(x, x) for x in r["lines"]) or "Pokémon (set not named)"
        if r["state"] == "open" and (p is None or p["state"] != "open"):
            ev.append({"kind": "raffle_open", "alert": True, "set": "raffle", "url": r["url"],
                       "title": f"Raffle OPEN: {r['shop_name']}", "text": f"{r['title']} — {lines}. Enter yourself via the form."})
        elif r["state"] == "closed" and p is not None and p["state"] == "open":
            ev.append({"kind": "raffle_closed", "alert": True, "set": "raffle", "url": r["url"],
                       "title": f"Raffle closed: {r['shop_name']}", "text": r["title"]})
    pd = {d["id"]: d for d in prev.get("drawings", [])}
    for d in cur["drawings"]:
        p = pd.get(d["id"], {})
        if d["state"] == "possible" and p.get("state") != "possible":
            ev.append({"kind": "drawing", "alert": True, "set": "drawing", "url": d["url"],
                       "title": f"Check now: {d['name']}", "text": d["detail"]})
        elif p.get("state") == "possible" and d["state"] == "none":
            ev.append({"kind": "drawing_gone", "alert": True, "set": "drawing", "url": d["url"],
                       "title": f"Gone: {d['name']}", "text": "drawing no longer shown"})
    return ev


def send_ntfy(events, topic, dashboard):
    if not topic:
        print("NTFY_TOPIC not set; skipping push alerts")
        return
    alerts = [e for e in events if e["alert"]]
    if not alerts:
        return
    batch = alerts[:6]
    if len(alerts) > 6:
        batch.append({"title": f"+{len(alerts) - 6} more changes", "text": "See the dashboard", "url": dashboard,
                      "kind": "summary"})
    for e in batch:
        prio = 5 if e["kind"] in ("raffle_open", "drawing") else 4 if e["kind"] in ("back_in_stock", "new_listing") else 3
        body = {"topic": topic, "title": e["title"][:120], "message": e["text"] + "\n" + e["url"],
                "click": e["url"], "priority": prio, "tags": ["zap"],
                "actions": [{"action": "view", "label": "Open listing", "url": e["url"]},
                            {"action": "view", "label": "Dashboard", "url": dashboard}]}
        try:
            req = urllib.request.Request("https://ntfy.sh/", data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=15).read()
        except Exception as ex:
            print("ntfy error:", ex)


# ---------------------------------------------------------------- main

def load_prev():
    """Previous state: prefer the live Pages copy (no commits needed), fall back to the repo copy."""
    base = os.environ.get("DASHBOARD_URL", "").rstrip("/")
    if base:
        try:
            st = fetch_json(f"{base}/data/status.json?t={int(time.time())}")
            its = fetch_json(f"{base}/data/items.json?t={int(time.time())}")
            if st.get("schema") == 2:
                return st, its.get("items", [])
        except Exception as e:
            print("live previous state unavailable:", str(e)[:80])
    try:
        st = json.load(open(STATUS_PATH))
        its = json.load(open(ITEMS_PATH)).get("items", [])
        if st.get("schema") == 2:
            return st, its
    except Exception:
        pass
    return None, []


def fingerprint(items, st):
    core = [sorted((i["id"], i["price"], i["available"]) for i in items),
            sorted((r["id"], r["state"]) for r in st["raffles"]), sorted((d["id"], d["state"]) for d in st["drawings"])]
    return hashlib.sha256(json.dumps(core).encode()).hexdigest()


def main():
    cfg = json.load(open(CONFIG_PATH))
    for s in cfg["shopify_shops"]:
        if any(b in s["domain"] for b in cfg.get("blocked_domains", [])):
            sys.exit(f"Refusing blocked/fake domain {s['domain']}")
    prev, prev_items = load_prev()
    checked = now_iso()
    seed = prev is None
    if prev and (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(prev["last_checked"].replace("Z", "+00:00"))).total_seconds() > 6 * 3600:
        print("previous state is older than 6h: re-seeding without alerts")
        seed = True
    items, sources = [], []
    deadline = time.time() + float(os.environ.get("SHOP_BUDGET_SECONDS", "360"))
    fresh_sec = float(os.environ.get("SHOP_FRESH_SECONDS", "2700"))  # ~45 min; keep per-shop reads about hourly
    # Set FORCE_SHOP_REFRESH=1 to re-read every shop even if it was checked recently.
    force = os.environ.get("FORCE_SHOP_REFRESH", "").lower() in ("1", "true")
    prev_src = {s["id"]: s for s in (prev or {}).get("sources", [])}

    def shop_age(ps):
        ts = ps.get("checked_at")
        if not ts or ps.get("status") != "ok":
            return None
        try:
            return (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))).total_seconds()
        except Exception:
            return None

    to_scan = []
    skipped = 0
    for s in cfg["shopify_shops"]:
        ps = prev_src.get("shop:" + s["id"], {})
        age = shop_age(ps)
        if not force and not seed and age is not None and age < fresh_sec:
            its = [dict(i) for i in prev_items if i["shop"] == s["id"] and not i.get("stale")]
            items += its
            sources.append({"id": "shop:" + s["id"], "name": s["name"], "url": f"https://{s['domain']}",
                            "ok": True, "status": "skipped", "kind": "shop",
                            "checked_at": ps.get("checked_at"),
                            "detail": f"reused {len(its)} listings checked {int(age // 60)} min ago"})
            skipped += 1
        else:
            to_scan.append(s)
    with cf.ThreadPoolExecutor(6) as ex:
        draw_f = [ex.submit(check_drawing, d, cfg) for d in cfg.get("drawing_pages", [])]
        raffle_f = ex.submit(check_raffles, cfg)
        shop_f = {s["id"]: ex.submit(scan_shop, s, cfg, deadline) for s in to_scan}
        for s in to_scan:
            try:
                its, status, detail = shop_f[s["id"]].result()
            except Exception as e:
                its, status, detail = [], "failed", f"error: {str(e)[:80]}"
            if status != "ok":  # keep last-known listings we couldn't re-read, marked stale
                seen = {i["id"] for i in its}
                its += [dict(i, stale=True) for i in prev_items if i["shop"] == s["id"] and i["id"] not in seen]
            items += its
            ps = prev_src.get("shop:" + s["id"], {})
            sources.append({"id": "shop:" + s["id"], "name": s["name"], "url": f"https://{s['domain']}",
                            "ok": status == "ok", "status": status, "detail": detail, "kind": "shop",
                            "checked_at": checked if status == "ok" else ps.get("checked_at")})
        raffles, rsrc = raffle_f.result()
        drawings = [f.result() for f in draw_f]
    order = {("shop:" + s["id"]): i for i, s in enumerate(cfg["shopify_shops"])}
    sources.sort(key=lambda src: order.get(src["id"], 1000))
    sources += rsrc
    for d in drawings:
        sources.append({"id": "drawing:" + d["id"], "name": d["name"], "url": d["url"],
                        "ok": d["state"] != "blocked", "detail": d["detail"], "kind": "drawing"})
    # de-duplicate (same product reachable through two collections)
    uniq = {}
    for i in items:
        uniq.setdefault(i["id"], i)
    items = sorted(uniq.values(), key=lambda i: (i["lang"], i["set"], not i["available"], i["price"]))

    # per-language set summary for the home screen
    langs = []
    for L in cfg["languages"]:
        sets = []
        for s in cfg["sets"]:
            its = [i for i in items if i["lang"] == L["id"] and i["set"] == s["id"]]
            if not its:
                continue
            ins = [i for i in its if i["available"]]
            near = [i["price"] for i in ins if i["tier"] == "near_msrp"]
            sets.append({"id": s["id"], "listings": len(its), "in_stock": len(ins),
                         "cheapest": min((i["price"] for i in ins), default=None),
                         "near_msrp": len(near)})
        if sets:
            langs.append({**L, "sets": sets, "listings": sum(x["listings"] for x in sets)})
    manifest = {}
    mpath = os.path.join(ROOT, "docs", "assets", "sets", "manifest.json")
    if os.path.exists(mpath):
        manifest = json.load(open(mpath))
    set_meta = []
    for s in cfg["sets"]:
        logos = {k.rsplit("-", 1)[1]: "assets/sets/" + v["file"] for k, v in manifest.items() if k.rsplit("-", 1)[0] == s["id"]}
        set_meta.append({"id": s["id"], "name": s["name"], "era": s["era"], "code": s["code"], "logos": logos})

    cur = {"schema": 2, "last_checked": checked, "languages": langs, "sets": set_meta,
           "groups": GROUP_ORDER, "alert_sets": cfg.get("alert_sets", []),
           "raffles": raffles, "drawings": drawings, "sources": sources,
           "counts": {"items": len(items), "in_stock": sum(i["available"] for i in items)}}
    events = [] if seed else diff(prev, prev_items, cur, items, cfg)
    hist = (prev or {}).get("history", []) if prev else []
    # Dedupe alerts against recent history so a queued/repeated run, or a stale
    # Pages read, never sends the same ntfy push twice.
    def event_key(e):
        return (e.get("kind"), e.get("url", ""), e.get("title", ""), e.get("text", ""))
    seen = {event_key(h) for h in hist}
    events = [e for e in events if event_key(e) not in seen]
    if seed:
        hist = [{"ts": checked, "kind": "seed", "set": "", "title": "Watcher (re)started",
                 "text": f"Tracking {len(items)} listings across {len(langs)} languages", "url": ""}] + hist
    cur["history"] = ([dict(e, ts=checked) for e in events] + hist)[:HISTORY_LIMIT]
    cur["fingerprint"] = fingerprint(items, cur)
    changed = seed or (prev or {}).get("fingerprint") != cur["fingerprint"]
    cur["last_data_change"] = checked if changed else prev.get("last_data_change", checked)
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(STATUS_PATH, "w") as fh:
        json.dump(cur, fh, indent=1, ensure_ascii=False)
    with open(ITEMS_PATH, "w") as fh:
        json.dump({"last_checked": checked, "items": items}, fh, ensure_ascii=False, separators=(",", ":"))
    send_ntfy(events, os.environ.get("NTFY_TOPIC", "").strip(), os.environ.get("DASHBOARD_URL", ""))
    print(f"items={len(items)} langs={[ (l['id'], l['listings'], len(l['sets'])) for l in langs]} raffles={len(raffles)} "
          f"events={len(events)} alerts={sum(e['alert'] for e in events)} seed={seed} shops_scanned={len(to_scan)} shops_skipped={skipped}")
    for s in sources:
        print(("OK   " if s["ok"] else "WARN ") + s["name"] + ": " + s["detail"])


if __name__ == "__main__":
    main()
