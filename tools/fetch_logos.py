#!/usr/bin/env python3
"""One-time helper: download set logos from Bulbagarden Archives into docs/assets/sets/
so the dashboard never hotlinks them. Re-run after adding sets to config/products.json."""
import json, os, re, time, urllib.parse, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "docs", "assets", "sets")
API = "https://archives.bulbagarden.net/w/api.php"
UA = {"User-Agent": "PokemonRaffleWatch/1.0 (personal hobby dashboard; logo cache)"}


def api(params):
    u = API + "?" + urllib.parse.urlencode(dict(params, format="json"))
    return json.load(urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=30))


def find(query, lang):
    suffix = {"en": "EN", "ja": "JP"}.get(lang, "")
    res = api({"action": "query", "list": "search", "srnamespace": 6, "srlimit": 10, "srsearch": query})["query"]["search"]
    titles = [r["title"] for r in res if "logo" in r["title"].lower() and r["title"].lower().endswith(".png")]
    titles.sort(key=lambda t: (suffix not in t, len(t)))
    return titles[0] if titles else None


def main():
    cfg = json.load(open(os.path.join(ROOT, "config", "products.json")))
    os.makedirs(OUT, exist_ok=True)
    manifest_path = os.path.join(OUT, "manifest.json")
    manifest = json.load(open(manifest_path)) if os.path.exists(manifest_path) else {}
    for s in cfg["sets"]:
        for lang, query in s.get("logos", {}).items():
            key = f"{s['id']}-{lang}"
            if key in manifest and os.path.exists(os.path.join(OUT, manifest[key]["file"])):
                continue
            try:
                title = find(query, lang)
                if not title:
                    print("no logo:", key, query); continue
                info = api({"action": "query", "titles": title, "prop": "imageinfo", "iiprop": "url", "iiurlwidth": 360})
                page = next(iter(info["query"]["pages"].values()))
                ii = page["imageinfo"][0]
                url = ii.get("thumburl") or ii["url"]
                fn = key + ".png"
                data = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30).read()
                open(os.path.join(OUT, fn), "wb").write(data)
                try:  # shrink to a small WebP if Pillow is installed
                    from PIL import Image
                    im = Image.open(os.path.join(OUT, fn)); im.thumbnail((320, 160))
                    im.save(os.path.join(OUT, key + ".webp"), "WEBP", quality=82, method=6)
                    os.remove(os.path.join(OUT, fn)); fn = key + ".webp"
                except ImportError:
                    pass
                manifest[key] = {"file": fn, "source": ii.get("descriptionurl", ""), "title": title}
                print("ok:", key, title, len(data))
            except Exception as e:
                print("error:", key, e)
            time.sleep(0.5)
    json.dump(manifest, open(manifest_path, "w"), indent=1, sort_keys=True)


if __name__ == "__main__":
    main()
