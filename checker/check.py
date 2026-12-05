#!/usr/bin/env python3
"""Pokémon Raffle Watch checker.

Reads public pages only (no sign-in, no buying, no raffle entry), writes
docs/data/status.json, and sends ntfy.sh push alerts when something changes.
Standard library only, so it runs on a stock GitHub Actions runner.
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
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(ROOT, "config", "products.json")
STATUS_PATH = os.path.join(ROOT, "docs", "data", "status.json")
HISTORY_LIMIT = 300
TIMEOUT = 25

BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip",
}


def now_iso():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def norm(s):
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.replace("\u2013", "-").replace("\u2014", "-")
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


import threading
import time

_pace_lock = threading.Lock()
_last_req = [0.0]
PACE_SECONDS = float(os.environ.get("SHOP_PACE_SECONDS", "1.0"))


def fetch_json(url, paced=False):
    """GET JSON. paced=True spaces requests out and backs off on HTTP 429 (Shopify rate limits)."""
    hdrs = {"User-Agent": BROWSER_HEADERS["User-Agent"], "Accept": "application/json"}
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
            if e.code in (429, 430, 503) and attempt < len(delays):
                ra = e.headers.get("Retry-After") if e.headers else None
                try:
                    pause = min(60, max(delays[attempt], float(ra))) if ra else delays[attempt]
                except ValueError:
                    pause = delays[attempt]
                time.sleep(pause)
                continue
            raise


# ---------------------------------------------------------------- products

SINGLE_RE = re.compile(r"(\b\d{1,3}\s*/\s*\d{1,3}\b|#\s?\d{1,3}\b|\b(near mint|lightly played|moderately played|heavily played|damaged|holofoil|reverse holo|illustration rare|full art|secret rare|ultra rare|double rare|supporter|promo card only)\b)")


def classify_line(title, cfg):
    t = norm(title)
    # resale of big-box-store exclusives: out of scope for this watcher
    m = re.search(r"([a-z']+) exclusive", t)
    if m and m.group(1) not in ("center", "pokemon", "(exclusive)"):
        return None
    if re.search(r"\s-\s\d{1,3}\s\(", t) or ("classic collection" in t and not any(k in t for k in (" pack", " box", "booster"))):
        return None
    if SINGLE_RE.search(t) and not any(k in t for k in ("elite trainer", "booster", "collection box", "blister")):
        return None
    for w in cfg["exclude_words"]:
        if norm(w).strip() and norm(w).strip() in t:
            return None
    for line in cfg["lines"]:
        if all(has_term(t, m) for m in line["must_match_all"]):
            return line["id"]
    return None


def product_type(title, line_id, cfg):
    t = norm(title)
    for row in cfg["msrp_reference"]:
        ok = True
        if "match" in row:
            ok = all(has_term(t, m) for m in row["match"])
        if ok and "match_any" in row:
            ok = any(has_term(t, m) for m in row["match_any"])
        if ok:
            msrp = row.get("line_overrides", {}).get(line_id, row.get("msrp"))
            return row["type"], msrp
    return "Other", None


def shopify_product(shop, handle):
    d = fetch_json(f"https://{shop['domain']}/products/{urllib.parse.quote(handle)}.js", paced=True)
    return d


def items_from_product(shop, p, cfg):
    line = classify_line(p.get("title", ""), cfg)
    if not line:
        return []
    url = f"https://{shop['domain']}/products/{p['handle']}"
    variants = p.get("variants") or []
    multi = len(variants) > 1
    out = []
    for v in variants or [{"id": 0, "price": p.get("price"), "available": p.get("available"), "title": ""}]:
        vt = (v.get("title") or "").strip()
        if SINGLE_RE.search(norm(vt)) or "(nm)" in vt.lower() or "nm(sealed)" in vt.lower():
            continue  # graded/condition variants = singles
        if vt.lower() == "default title":
            vt = ""
        full = p["title"] + (f" — {vt}" if multi and vt else "")
        ptype, msrp = product_type(p["title"], line, cfg)
        price = (v.get("price") or 0) / 100.0
        tier = "unknown"
        if msrp:
            tier = "near_msrp" if price <= msrp * cfg.get("near_msrp_tolerance", 1.2) else "markup"
        out.append({
            "id": f"{shop['id']}:{p['handle']}:{v.get('id') if multi else 0}",
            "line": line,
            "shop": shop["id"],
            "shop_name": shop["name"],
            "region": shop.get("region", "Online shop"),
            "title": full,
            "type": ptype,
            "url": url + (f"?variant={v['id']}" if multi and v.get("id") else ""),
            "price": round(price, 2),
            "available": bool(v.get("available")),
            "preorder": "preorder" in norm(p["title"]) or "pre-order" in norm(p["title"]),
            "msrp": msrp,
            "tier": tier,
        })
    return out


def from_suggest(p):
    """Turn a predictive-search result into the same shape as /products/<handle>.js (single price)."""
    price = int(round(float(p.get("price") or 0) * 100))
    return {"title": p.get("title", ""), "handle": p["handle"], "price": price, "available": p.get("available"),
            "variants": [{"id": 0, "price": price, "available": p.get("available"), "title": ""}]}


def check_shop(shop, cfg):
    pinned = set(h["handle"] for h in cfg.get("pinned_shopify_handles", []) if h["shop"] == shop["id"])
    found = {}
    errors, good = 0, 0
    first_err = []
    for line in cfg["lines"]:
        for n, q in enumerate(line["queries"]):
            u = f"https://{shop['domain']}/search/suggest.json?" + urllib.parse.urlencode(
                {"q": q, "resources[type]": "product", "resources[limit]": 10})
            try:
                d = fetch_json(u, paced=True)
                good += 1
                prods = d["resources"]["results"]["products"]
                for p in prods:
                    if classify_line(p.get("title", ""), cfg):
                        found[p["handle"]] = p
                if n == 0 and len(prods) < 10:
                    break  # the broad search already returned everything; skip narrower ones
            except Exception as e:
                errors += 1
                first_err.append(str(e)[:70])
                if "429" in str(e):
                    break  # rate-limited even after backing off: stop hammering this shop
        if first_err and "429" in first_err[-1]:
            break
    items = []
    limited = bool(first_err and "429" in first_err[-1])
    for h in sorted(set(found) | pinned):
        p = found.get(h)
        need_variants = not limited and (h in pinned or p is None or p.get("price_min") != p.get("price_max"))
        if limited and p is None:
            continue
        if not need_variants:
            items += items_from_product(shop, from_suggest(p), cfg)
            continue
        try:
            items += items_from_product(shop, shopify_product(shop, h), cfg)
        except urllib.error.HTTPError as e:
            if e.code != 404:
                errors += 1
                first_err.append(str(e)[:70])
                if p:
                    items += items_from_product(shop, from_suggest(p), cfg)
        except Exception as e:
            errors += 1
            first_err.append(str(e)[:70])
            if p:
                items += items_from_product(shop, from_suggest(p), cfg)
    status = "ok" if errors == 0 else ("partial" if good else "failed")
    detail = f"{len(items)} matching listings" + (f", {errors} request errors (e.g. {first_err[0]})" if errors else "")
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
    lines = [l["id"] for l in cfg["lines"] if all(has_term(blob, x) for x in l["must_match_all"])]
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
        hits = [l["name"] for l in cfg["lines"] if all(has_term(blob, x) for x in l["must_match_all"])]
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


def diff(prev, cur, cfg):
    """Return list of change events; empty on the very first run (seed)."""
    if not prev:
        return []
    names = {l["id"]: l["name"] for l in cfg["lines"]}
    ev = []
    ok_shops = {s["id"].split(":", 1)[1] for s in cur["sources"] if s["id"].startswith("shop:") and s["ok"]}
    pi = {i["id"]: i for i in prev.get("items", [])}
    ci = {i["id"]: i for i in cur["items"]}
    for k, i in ci.items():
        p = pi.get(k)
        if i.get("stale"):
            continue
        tag = "near MSRP" if i["tier"] == "near_msrp" else ("above MSRP" if i["tier"] == "markup" else "MSRP n/a")
        if p is None:
            if i["available"]:
                ev.append({"kind": "new_listing", "alert": i["tier"] != "markup", "line": i["line"], "url": i["url"],
                           "title": f"New: {i['title']}",
                           "text": f"{i['shop_name']} {money(i['price'])} ({tag}){' preorder' if i['preorder'] else ''} — in stock"})
            continue
        if i["available"] and not p["available"]:
            ev.append({"kind": "back_in_stock", "alert": i["tier"] != "markup", "line": i["line"], "url": i["url"],
                       "title": f"In stock: {i['title']}", "text": f"{i['shop_name']} {money(i['price'])} ({tag})"})
        elif not i["available"] and p["available"]:
            ev.append({"kind": "sold_out", "alert": False, "line": i["line"], "url": i["url"],
                       "title": f"Sold out: {i['title']}", "text": f"{i['shop_name']} (was {money(p['price'])})"})
        if abs(i["price"] - p["price"]) >= 0.5:
            drop = i["price"] < p["price"]
            big = drop and (p["price"] - i["price"]) / max(p["price"], 0.01) >= 0.05
            became_near = i["tier"] == "near_msrp" and p.get("tier") != "near_msrp"
            ev.append({"kind": "price_change", "alert": bool(i["available"] and (big or became_near)),
                       "line": i["line"], "url": i["url"],
                       "title": f"Price {'drop' if drop else 'up'}: {i['title']}",
                       "text": f"{i['shop_name']} {money(p['price'])} → {money(i['price'])} ({tag})"})
    for k, p in pi.items():
        if k not in ci and p["shop"] in ok_shops and p["available"]:
            ev.append({"kind": "removed", "alert": False, "line": p["line"], "url": p["url"],
                       "title": f"Listing gone: {p['title']}", "text": p["shop_name"]})
    pr = {r["id"]: r for r in prev.get("raffles", [])}
    for r in cur["raffles"]:
        p = pr.get(r["id"])
        lines = ", ".join(names.get(x, x) for x in r["lines"]) or "Pokémon (set not named)"
        if r["state"] == "open" and (p is None or p["state"] != "open"):
            ev.append({"kind": "raffle_open", "alert": True, "line": r["lines"][0] if r["lines"] else "local",
                       "url": r["url"], "title": f"Raffle OPEN: {r['shop_name']}",
                       "text": f"{r['title']} — {lines}. Enter yourself via the form."})
        elif r["state"] == "closed" and p is not None and p["state"] == "open":
            ev.append({"kind": "raffle_closed", "alert": True, "line": r["lines"][0] if r["lines"] else "local",
                       "url": r["url"], "title": f"Raffle closed: {r['shop_name']}", "text": r["title"]})
    pd = {d["id"]: d for d in prev.get("drawings", [])}
    for d in cur["drawings"]:
        p = pd.get(d["id"], {})
        if d["state"] == "possible" and p.get("state") != "possible":
            ev.append({"kind": "drawing", "alert": True, "line": "drawing", "url": d["url"],
                       "title": f"Check now: {d['name']}", "text": d["detail"]})
        elif p.get("state") == "possible" and d["state"] == "none":
            ev.append({"kind": "drawing_gone", "alert": True, "line": "drawing", "url": d["url"],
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

def fingerprint(st):
    core = {
        "items": sorted((i["id"], i["price"], i["available"], i["title"]) for i in st["items"]),
        "raffles": sorted((r["id"], r["state"], r.get("on_page_now")) for r in st["raffles"]),
        "drawings": sorted((d["id"], d["state"]) for d in st["drawings"]),
        "sources": sorted((s["id"], s.get("status", s["ok"])) for s in st["sources"]),
    }
    return hashlib.sha256(json.dumps(core, sort_keys=True).encode()).hexdigest()


def main():
    cfg = json.load(open(CONFIG_PATH))
    for s in cfg["shopify_shops"]:
        if any(b in s["domain"] for b in cfg.get("blocked_domains", [])):
            sys.exit(f"Refusing blocked/fake domain {s['domain']}")
    prev = None
    if os.path.exists(STATUS_PATH):
        try:
            prev = json.load(open(STATUS_PATH))
        except Exception:
            prev = None
    checked = now_iso()
    items, sources = [], []
    prev_items = (prev or {}).get("items", [])
    with cf.ThreadPoolExecutor(4) as ex:
        draw_f = [ex.submit(check_drawing, d, cfg) for d in cfg.get("drawing_pages", [])]
        raffle_f = ex.submit(check_raffles, cfg)
        shops = cfg["shopify_shops"]
        rot = dt.datetime.now(dt.timezone.utc).hour % max(1, len(shops))
        order = shops[:1] + (shops[1:][rot:] + shops[1:][:rot])  # CromaTCG (local) always first; rotate the rest
        budget_end = time.time() + float(os.environ.get("SHOP_BUDGET_SECONDS", "420"))
        for s in order:  # one shop at a time, paced, to stay under Shopify rate limits
            if time.time() > budget_end:
                its, status, detail = [], "skipped", "skipped this run (time budget) — showing last-known listings"
            else:
                try:
                    its, status, detail = check_shop(s, cfg)
                except Exception as e:
                    its, status, detail = [], "failed", f"error: {str(e)[:80]}"
            if status != "ok":  # keep last-known listings we couldn't re-read, marked stale
                seen = {i["id"] for i in its}
                its += [dict(i, stale=True) for i in prev_items if i["shop"] == s["id"] and i["id"] not in seen]
            items += its
            sources.append({"id": "shop:" + s["id"], "name": s["name"], "url": f"https://{s['domain']}",
                            "ok": status == "ok", "status": status, "detail": detail, "kind": "shop"})
        idx = {"shop:" + x["id"]: n for n, x in enumerate(shops)}
        sources.sort(key=lambda x: idx.get(x["id"], 999))
        raffles, rsrc = raffle_f.result()
        drawings = [f.result() for f in draw_f]
    sources += rsrc
    for d in drawings:
        sources.append({"id": "drawing:" + d["id"], "name": d["name"], "url": d["url"],
                        "ok": d["state"] != "blocked", "detail": d["detail"], "kind": "drawing"})
    # carry first_seen / last_change
    pi = {i["id"]: i for i in (prev or {}).get("items", [])}
    for i in items:
        p = pi.get(i["id"])
        i["first_seen"] = p.get("first_seen", checked) if p else checked
        changed = not p or p["price"] != i["price"] or p["available"] != i["available"]
        i["last_change"] = checked if changed else p.get("last_change", checked)
    items.sort(key=lambda i: (i["line"], not i["available"], i["price"]))
    cur = {
        "schema": 1,
        "last_checked": checked,
        "lines": [{"id": l["id"], "name": l["name"]} for l in cfg["lines"]],
        "items": items,
        "raffles": raffles,
        "drawings": drawings,
        "sources": sources,
    }
    events = diff(prev, cur, cfg)
    hist = (prev or {}).get("history", [])
    if prev is None:
        hist = [{"ts": checked, "kind": "seed", "line": "", "title": "Watcher started",
                 "text": f"Tracking {len(items)} listings, {len(raffles)} raffle form(s)", "url": ""}]
    hist = [dict(e, ts=checked) for e in events] + hist
    cur["history"] = hist[:HISTORY_LIMIT]
    cur["fingerprint"] = fingerprint(cur)
    changed = prev is None or prev.get("fingerprint") != cur["fingerprint"] or bool(events)
    cur["last_data_change"] = checked if changed else (prev or {}).get("last_data_change", checked)
    os.makedirs(os.path.dirname(STATUS_PATH), exist_ok=True)
    with open(STATUS_PATH, "w") as fh:
        json.dump(cur, fh, indent=1, ensure_ascii=False)
    dashboard = os.environ.get("DASHBOARD_URL", "")
    send_ntfy(events, os.environ.get("NTFY_TOPIC", "").strip(), dashboard)
    print(f"items={len(items)} raffles={len(raffles)} events={len(events)} alerts={sum(e['alert'] for e in events)} changed={changed}")
    for s in sources:
        print(("OK   " if s["ok"] else "FAIL ") + s["name"] + ": " + s["detail"])
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a") as fh:
            fh.write(f"changed={'true' if changed else 'false'}\n")


if __name__ == "__main__":
    main()
