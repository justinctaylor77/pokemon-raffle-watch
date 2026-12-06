# Pokémon Raffle Watch

A free, fully automated tracker for **Pokémon TCG sealed product** across every current set: the Mega Evolution era, recent Scarlet & Violet sets, and specials like 30th Celebration. It covers **English, Japanese, Chinese and Korean** products from 21 card shops.

The home screen has a language picker. Choosing a language shows only the sets shops currently list in that language, each with its logo. Tapping a set opens its listings, grouped by product type (ETBs, booster boxes, bundles, packs and blisters, tins, collections, decks). Each group is sorted cheapest first, with near-MSRP listings kept apart from marked-up ones. Filters let you show in-stock only and near-MSRP only, and a search box covers everything.

Phone alerts stay **narrow**. They cover only the sets in `alert_sets` (30th Celebration, Delta Reign and Flowing Fists, English) plus raffle and drawing changes, so tracking every set doesn't spam you.

It costs $0 and runs on GitHub's servers. The repo is public, so GitHub Actions and Pages are free, and ntfy.sh is free.

**Dashboard:** https://justinctaylor77.github.io/pokemon-raffle-watch/

> Built-in safety rules: it only **reads public pages**. It never signs in, buys, or enters a raffle or drawing. Every listing links straight to the shop. Known fake storefronts (`pokemonscenters.com`, `pokemonstoreus.com`) are refused.

## How it works

1. `.github/workflows/check.yml` is scheduled at 13, 33, and 53 minutes past each hour (UTC). GitHub often starts a slot late or skips one; the next slot covers the gap. You can also start a run from the **Actions** tab with **Run workflow**. Overlapping runs are queued (not cancelled). Shops that were read successfully in the last ~45 minutes are skipped so catalogs are still fetched about once an hour; raffles and drawing pages are checked every run.
2. `checker/check.py` uses the Python standard library only. It does these checks:
   - **Shops:** reads each Shopify shop's public catalog (`/products.json`, 250 products per page). Requests are paced, it backs off on HTTP 429, and it stops a shop that keeps refusing. A run has a 6-minute shop budget and takes about 2–4 minutes in total. A shop that can't be read keeps its last-known listings, marked *stale*, so no false alerts fire.
   - **Classification:** each product is classified by **language** (title words like Japanese/JP, Chinese/S-Chinese/T-Chinese/CN, Korean/KR, plus Japanese-only set names), **set** (aliases in config), and **product type**. Singles, accessories, events and big-box-store exclusives are skipped.
   - **Local raffles:** Gamers Asylum pages are scanned for Google Form links, and each form is checked as open or closed.
   - **Walmart Collectibles Drawing page:** flagged only when the page itself names an alert set.
   - **Pokémon Center UPC pages:** usually bot-blocked, so the dashboard shows "open link to check".
3. The output is `docs/data/status.json` (summary, sets, raffles, history) and `docs/data/items.json` (all listings). The previous state is read back from the live site, so **nothing is committed on each run** and the dashboard is simply redeployed.
4. Set logos are cached in `docs/assets/sets/`, downloaded once from the Bulbagarden Archives with `python3 tools/fetch_logos.py`, so the site never hotlinks them. Sets without a logo get a styled placeholder. Product photos come from each shop's listing image.

## Get the phone alerts

1. Install the free **ntfy** app ([iPhone](https://apps.apple.com/app/ntfy/id1625396347) or [Android](https://play.google.com/store/apps/details?id=io.heckel.ntfy)).
2. Tap **+** (Subscribe to topic), leave the server as `ntfy.sh`, and enter the topic name you were given privately. It is stored as the repo secret `NTFY_TOPIC` and is deliberately not written anywhere in this repo.
3. To change the topic, run `gh secret set NTFY_TOPIC -R justinctaylor77/pokemon-raffle-watch`.

## Change what it watches

Everything is in **`config/products.json`**:

| Key | What it does |
|---|---|
| `sets` | Every tracked set: `id`, `name`, `era`, `code`, `aliases` (title words that identify it), `languages` it exists in, and `logos` (Bulbagarden search terms). Order matters: the first match wins. |
| `alert_sets` | The only sets that send phone alerts, e.g. `{"set": "delta-reign", "lang": "en"}`. |
| `languages` / `lang_hints` | Languages on the home screen, plus product names that imply a language when the title doesn't say. |
| `shop_collections` | For huge shops, read only their Pokémon sealed collections instead of the whole catalog. |
| `exclude_words` | Titles containing any of these words are ignored (foreign language, accessories, events and so on). |
| `msrp_reference` | Approximate reference MSRPs by product type, used to split **near MSRP** from **above MSRP (markup)**. `near_msrp_tolerance` is 1.20, meaning up to 20% over. |
| `shopify_shops` | Shopify card shops to search. Add `{ "id", "name", "domain", "region" }`. |
| `raffle_pages` / `pinned_forms` | Local shop pages to scan for Google Form raffles, plus known form links. |
| `drawing_pages` | Retailer drawing and product pages to watch. |

Commit the change and the next run picks it up.

## Run it locally

```bash
python3 checker/check.py          # writes docs/data/status.json (no alerts unless NTFY_TOPIC is set)
cd docs && python3 -m http.server # open http://localhost:8000
```

## Not covered

Rumors, social-media chatter, Discord or Reddit tips, and app-only drops behind a sign-in are not covered. Prices are shop list prices before tax and shipping. Reference MSRPs are approximate.
