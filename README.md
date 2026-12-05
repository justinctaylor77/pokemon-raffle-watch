# Pokémon Raffle Watch

A free, fully automated watcher for **Pokémon TCG sealed product** in three product lines:

- **30th Celebration**
- **Delta Reign (ME06)**
- **Flowing Fists (ME07)**

It checks once an hour on GitHub's servers. It updates a dashboard on GitHub Pages and sends phone push alerts through [ntfy](https://ntfy.sh) when something changes. Nothing runs on your computer, and it costs $0: the repo is public, so GitHub Actions minutes and Pages are free, and ntfy.sh is free.

**Dashboard:** https://justinctaylor77.github.io/pokemon-raffle-watch/

> Safety rules built in: it only **reads public pages**. It never signs in, never buys, and never enters a raffle or drawing. Every listing links straight to the shop so you decide. Known fake storefronts (`pokemonscenters.com`, `pokemonstoreus.com`) are refused.

## How it works

1. `.github/workflows/check.yml` runs every hour at :07 (GitHub's schedule is in UTC and can start a few minutes late). You can also start it from the **Actions** tab with **Run workflow**.
2. `checker/check.py` (Python standard library only, no paid APIs, no AI) does these checks:
   - **Card shops on Shopify** (CromaTCG in Lehi plus the other shops in the config): uses each shop's public search (`/search/suggest.json`) and product data (`/products/<handle>.js`) to read price and in-stock status, variant by variant. Singles, foreign-language items, accessories and events are filtered out.
   - **Local shop raffles** (Gamers Asylum, Ogden): scans their pages for Google Form raffle links, then opens each form to see whether it is **open or closed** and which of the three sets it mentions.
   - **Walmart Collectibles Drawing page**: reads the page data and flags it only when the page itself mentions one of the three sets.
   - **Pokémon Center 30th Celebration UPC pages**: these are usually bot-blocked. When blocked, the dashboard says "couldn't check automatically" and links the page. It never sends a false alert.
3. The results go to `docs/data/status.json`, which holds the current state plus a history of changes. That file is committed only when the data actually changes, so there is no hourly commit spam. The dashboard is redeployed every run, so "last checked" stays current.
4. The run compares results with the previous run and sends an **ntfy push** for:
   - a new listing or a restock (back in stock)
   - a price drop of 5% or more, or a price falling to near MSRP
   - a raffle form opening or closing
   - a drawing or product page that starts showing one of the three sets

   Every alert includes the direct link. To keep alerts quiet, restocks and new listings priced well above MSRP, sold-out changes, and price increases are logged on the dashboard without a push.

## Get the phone alerts

1. Install the free **ntfy** app ([iPhone](https://apps.apple.com/app/ntfy/id1625396347) or [Android](https://play.google.com/store/apps/details?id=io.heckel.ntfy)).
2. Tap **+** (Subscribe to topic), leave the server as `ntfy.sh`, and enter the topic name you were given privately. It is stored as the repo secret `NTFY_TOPIC` and is deliberately not written anywhere in this repo.
3. To change the topic, run `gh secret set NTFY_TOPIC -R justinctaylor77/pokemon-raffle-watch`.

## Change what it watches

Everything is in **`config/products.json`**:

| Key | What it does |
|---|---|
| `lines` | Product lines. `queries` are the search terms sent to each shop. `must_match_all` are words a listing title must contain. |
| `exclude_words` | Titles containing any of these words are ignored (foreign language, accessories, events and so on). |
| `msrp_reference` | Approximate reference MSRPs by product type, used to split **near MSRP** from **above MSRP (markup)**. `near_msrp_tolerance` is 1.20, meaning up to 20% over. |
| `shopify_shops` | Shopify card shops to search. Add `{ "id", "name", "domain", "region" }`. |
| `pinned_shopify_handles` | Specific product handles that are always checked. |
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
