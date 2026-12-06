(function () {
  "use strict";
  const TZ = "America/Denver";
  const app = document.getElementById("app");
  const q = document.getElementById("q");
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const safe = (u) => (/^https:\/\//i.test(u || "") ? u : "#");
  const money = (x) => (x == null ? "—" : "$" + Number(x).toFixed(2));
  const fmt = (iso) => iso ? new Date(iso).toLocaleString("en-US", { timeZone: TZ, month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) + " MT" : "—";
  const ago = (iso) => { const m = Math.round((Date.now() - new Date(iso)) / 60000); return m < 1 ? "just now" : m < 60 ? m + " min ago" : m < 2880 ? Math.round(m / 60) + " hr ago" : Math.round(m / 1440) + " days ago"; };
  const LS = { get: (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch (e) { return d; } }, set: (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} } };

  let S = null, ITEMS = null, itemsP = null;
  let lang = LS.get("lang", "en");
  let F = LS.get("filters", { inStock: true, nearOnly: false });
  const setById = {};
  const PALETTE = ["#e3350d", "#2563eb", "#7c3aed", "#0f766e", "#b45309", "#be185d", "#0369a1", "#4d7c0f"];

  function logo(set, lg, big) {
    const L = set.logos || {};
    const src = L[lg] || (lg !== "en" ? L.ja : null) || L.en || L.ja;
    if (src) return `<img src="${esc(src)}" alt="${esc(set.name)} logo" loading="lazy" decoding="async">`;
    let h = 0; for (const c of set.id) h = (h * 31 + c.charCodeAt(0)) >>> 0;
    const a = PALETTE[h % PALETTE.length], b = PALETTE[(h >> 3) % PALETTE.length];
    return `<div class="ph" style="background:linear-gradient(135deg,${a},${b})">${esc(set.name)}<small>${esc(set.code)}</small></div>`;
  }
  const isAlert = (setId, lg) => (S.alert_sets || []).some((a) => a.set === setId && (a.lang || "en") === lg);
  const loadItems = () => itemsP || (itemsP = fetch("data/items.json?t=" + Date.now(), { cache: "no-store" }).then((r) => r.json()).then((j) => (ITEMS = j.items)));

  function header() {
    const stale = Date.now() - new Date(S.last_checked) > 3 * 3600 * 1000;
    document.getElementById("checked").textContent = (stale ? "⚠ " : "") + "Checked " + fmt(S.last_checked) + " · " + ago(S.last_checked);
  }

  function langPicker() {
    return `<div class="langs" role="group" aria-label="Language">${S.languages.map((L) => `
      <button class="lang" data-lang="${esc(L.id)}" aria-pressed="${L.id === lang}"><span class="f">${L.flag || "🌐"}</span>
      <span><b>${esc(L.name)}</b><small>${esc(L.label || "")}${L.label ? " · " : ""}${L.sets.length} sets · ${L.listings} listings</small></span></button>`).join("")}</div>`;
  }

  function setCard(x, lg) {
    const set = setById[x.id];
    const near = x.near_msrp ? `<span class="pill near">${x.near_msrp} near MSRP</span>` : "";
    return `<a class="set" href="#/set/${esc(lg)}/${esc(x.id)}">
      ${isAlert(x.id, lg) ? '<span class="bell" title="Phone alerts on">🔔</span>' : ""}
      <div class="logo">${logo(set, lg)}</div>
      <div class="body"><div class="nm">${esc(set.name)}</div><div class="cd">${esc(set.code)}</div>
      <div class="st">${x.in_stock ? `<span class="pill in">${x.in_stock} in stock</span>` : '<span class="pill out">none in stock</span>'}${near}</div>
      <div class="cd" style="margin-top:4px">${x.cheapest != null ? "from " + money(x.cheapest) : ""}</div></div></a>`;
  }

  function raffleCard() {
    const r = S.raffles.map((f) => `<li>${f.state === "open" ? '<span class="pill open">OPEN</span>' : f.state === "closed" ? '<span class="pill out">Closed</span>' : '<span class="pill warn">Unknown</span>'}
      <a href="${esc(safe(f.url))}" target="_blank" rel="noopener">${esc(f.shop_name)}: ${esc(f.title)}</a> <span class="ts">${esc(f.region || "")}${f.on_page_now ? "" : " · no longer on shop page"}</span></li>`).join("");
    const d = S.drawings.map((x) => `<li>${x.state === "possible" ? '<span class="pill open">Check now</span>' : x.state === "none" ? '<span class="pill out">Nothing for alert sets</span>' : '<span class="pill warn">Open link to check</span>'}
      <a href="${esc(safe(x.url))}" target="_blank" rel="noopener">${esc(x.name)}</a><br><span class="ts">${esc(x.detail)}</span></li>`).join("");
    return `<section class="card" id="raffles"><h2>🎟️ Raffles &amp; drawings</h2>
      <h3>Local shop raffles</h3><ul class="list">${r || '<li class="empty">No Pokémon raffle forms on local shop pages right now.</li>'}</ul>
      <p class="ts">Watched: Gamers Asylum (Ogden) pages for Google Form raffles. You enter yourself through the form.</p>
      <h3>Retailer drawings &amp; invite pages</h3><ul class="list">${d}</ul></section>`;
  }

  function historyCard() {
    const names = Object.fromEntries(S.sets.map((s) => [s.id, s.name]));
    const h = S.history.slice(0, 40).map((e) => `<li><span class="ts">${fmt(e.ts)}${names[e.set] ? " · " + esc(names[e.set]) : ""}</span><br>${e.url ? `<a href="${esc(safe(e.url))}" target="_blank" rel="noopener">${esc(e.title)}</a>` : esc(e.title)} — ${esc(e.text)}</li>`).join("");
    return `<section class="card"><h2>🕒 Recent changes</h2><p class="ts">Tracked for the 🔔 alert sets plus raffles and drawings.</p><ol class="list">${h || '<li class="empty">No changes yet.</li>'}</ol></section>`;
  }

  function aboutCard() {
    const src = S.sources.map((s) => `<li>${s.ok ? "✅" : "⚠️"} <a href="${esc(safe(s.url))}" target="_blank" rel="noopener">${esc(s.name)}</a> <span class="ts">${esc(s.detail)}</span></li>`).join("");
    return `<section class="card"><h2>ℹ️ About this page</h2><ul class="list">
      <li>Checks ${S.sources.filter((s) => s.kind === "shop").length} card shops' public catalogs throughout the day (shops about hourly; raffles each run). It never signs in, buys, or enters raffles. Every listing links straight to the shop.</li>
      <li><b>Rumors and social-media chatter aren't covered.</b> A drawing only shows "Check now" when the retailer's own page mentions an alert set.</li>
      <li>"Near MSRP" means up to about 20% over a reference MSRP (English products only; references are approximate). Prices are before tax and shipping.</li>
      <li>Phone alerts (🔔) cover only: ${(S.alert_sets || []).map((a) => esc((setById[a.set] || {}).name || a.set) + " (" + esc(a.lang) + ")").join(", ")}, plus raffle and drawing changes.</li></ul>
      <details><summary>Sources (${S.sources.filter((s) => s.ok).length}/${S.sources.length} working)</summary><ul class="list">${src}</ul></details></section>`;
  }

  function home() {
    const L = S.languages.find((x) => x.id === lang) || S.languages[0];
    lang = L.id;
    const byEra = {};
    for (const x of L.sets) { const e = setById[x.id].era; (byEra[e] = byEra[e] || []).push(x); }
    const hot = [...S.raffles.filter((r) => r.state === "open").map((r) => `<li><span class="pill open">Raffle open</span> <a href="${esc(safe(r.url))}" target="_blank" rel="noopener">${esc(r.shop_name)}: ${esc(r.title)}</a></li>`),
      ...S.drawings.filter((d) => d.state === "possible").map((d) => `<li><span class="pill open">Check now</span> <a href="${esc(safe(d.url))}" target="_blank" rel="noopener">${esc(d.name)}</a></li>`)];
    app.innerHTML = `${hot.length ? `<section class="card hot"><h2>⚡ Act now</h2><ul class="list">${hot.join("")}</ul></section>` : ""}
      <section><h1>Choose a language</h1><p class="muted" style="margin:0 0 6px">Sets shown are the ones shops currently list in that language.</p>${langPicker()}</section>
      ${Object.entries(byEra).map(([era, xs]) => `<div class="era">${esc(era)}</div><div class="sets">${xs.map((x) => setCard(x, lang)).join("")}</div>`).join("")}
      <div class="grid2">${raffleCard()}${historyCard()}</div>${aboutCard()}`;
    app.querySelectorAll(".lang").forEach((b) => b.addEventListener("click", () => { lang = b.dataset.lang; LS.set("lang", lang); home(); }));
  }

  function row(i) {
    const tier = i.tier === "near_msrp" ? '<span class="pill near">near MSRP</span>' : i.tier === "markup" ? '<span class="pill markup">above MSRP</span>' : "";
    const img = i.img ? `<img class="thumb" src="${esc(safe(i.img))}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer">` : '<div class="thumb"></div>';
    return `<div class="row">${img}<div><a class="t" href="${esc(safe(i.url))}" target="_blank" rel="noopener">${esc(i.title)}</a>
      <div class="meta">${i.available ? '<span class="pill in">In stock</span>' : '<span class="pill out">Sold out</span>'}${tier}${i.preorder ? '<span class="pill unk">preorder</span>' : ""}${i.zh ? `<span class="pill unk">${esc(i.zh)}</span>` : ""}${i.stale ? '<span class="pill warn">stale</span>' : ""}<span><b>${esc(i.shop_name)}</b>${i.region && i.region !== "Online shop" ? " · " + esc(i.region) : ""}</span></div></div>
      <div class="price">${money(i.price)}${i.msrp ? `<small>MSRP ~${money(i.msrp)}</small>` : ""}</div></div>`;
  }

  function filtersBar() {
    return `<div class="filters"><button class="chip" data-f="inStock" aria-pressed="${!!F.inStock}">In stock only</button>
      <button class="chip" data-f="nearOnly" aria-pressed="${!!F.nearOnly}">Near MSRP only</button></div>`;
  }
  function bindFilters(rerender) {
    app.querySelectorAll(".chip[data-f]").forEach((b) => b.addEventListener("click", () => { F[b.dataset.f] = !F[b.dataset.f]; LS.set("filters", F); rerender(); }));
  }
  const applyF = (xs) => xs.filter((i) => (!F.inStock || i.available) && (!F.nearOnly || i.tier === "near_msrp"));

  function groupLists(list) {
    const groups = {};
    for (const i of list) (groups[i.group] = groups[i.group] || []).push(i);
    const order = (S.groups || []).concat(Object.keys(groups).filter((g) => !(S.groups || []).includes(g)));
    return order.filter((g) => groups[g]).map((g) => {
      const xs = groups[g].sort((a, b) => (b.available - a.available) || a.price - b.price);
      const near = xs.filter((i) => i.tier === "near_msrp"), mk = xs.filter((i) => i.tier === "markup"), un = xs.filter((i) => i.tier === "unknown");
      const part = (t, a) => a.length ? `<div class="sub">${t} (${a.length})</div>${a.map(row).join("")}` : "";
      const body = near.length || mk.length ? part("At / near MSRP", near) + part("Above MSRP (marked up)", mk) + part("MSRP not known", un) : un.map(row).join("");
      return `<section class="card"><h2>${esc(g)} <span class="ts">${xs.length}</span></h2>${body}</section>`;
    }).join("");
  }

  async function setPage(lg, id) {
    const set = setById[id];
    if (!set) return home();
    app.innerHTML = `<p class="muted pad">Loading listings…</p>`;
    await loadItems();
    const draw = () => {
      const all = ITEMS.filter((i) => i.set === id && i.lang === lg);
      const shown = applyF(all);
      const L = S.languages.find((x) => x.id === lg) || { name: lg };
      app.innerHTML = `<a class="back" href="#/">← All ${esc(L.name)} sets</a>
        <section class="card"><div class="sethead"><div class="logo">${logo(set, lg, true)}</div><div><h1>${esc(set.name)}</h1>
        <div class="muted">${esc(set.code)} · ${esc(set.era)} · ${esc(L.name)}</div>
        <div class="meta">${all.filter((i) => i.available).length} in stock of ${all.length} listings${isAlert(id, lg) ? " · 🔔 phone alerts on" : ""}</div></div></div>${filtersBar()}</section>
        ${shown.length ? groupLists(shown) : `<p class="empty pad">Nothing matches the filters. ${F.inStock || F.nearOnly ? "Try turning filters off." : ""}</p>`}`;
      bindFilters(draw);
      window.scrollTo(0, 0);
    };
    draw();
  }

  async function searchPage(term) {
    app.innerHTML = `<p class="muted pad">Searching…</p>`;
    await loadItems();
    const draw = () => {
      const words = term.toLowerCase().split(/\s+/).filter(Boolean);
      const L = S.languages.find((x) => x.id === lang) || { name: lang };
      const hay = (i) => (i.title + " " + i.shop_name + " " + i.type + " " + (setById[i.set] || {}).name).toLowerCase();
      const res = applyF(ITEMS.filter((i) => i.lang === lang && words.every((w) => hay(i).includes(w)))).sort((a, b) => (b.available - a.available) || a.price - b.price);
      app.innerHTML = `<a class="back" href="#/">← Home</a><section class="card"><h1>“${esc(term)}”</h1><div class="muted">${res.length} ${esc(L.name)} listing(s), cheapest first</div>${filtersBar()}</section>
        <section class="card">${res.slice(0, 150).map(row).join("") || '<p class="empty">No matches.</p>'}${res.length > 150 ? '<p class="ts">Showing the first 150.</p>' : ""}</section>`;
      bindFilters(draw);
    };
    draw();
  }

  function route() {
    if (!S) return;
    const h = location.hash.replace(/^#\/?/, "").split("/").map(decodeURIComponent);
    if (h[0] === "set" && h[1] && h[2]) { lang = h[1]; LS.set("lang", lang); return setPage(h[1], h[2]); }
    if (h[0] === "search" && h[1]) return searchPage(h.slice(1).join("/"));
    q.value = "";
    home();
  }

  let qt = null;
  q.addEventListener("input", () => { clearTimeout(qt); qt = setTimeout(() => { const v = q.value.trim(); location.hash = v ? "#/search/" + encodeURIComponent(v) : "#/"; }, 350); });
  window.addEventListener("hashchange", route);

  fetch("data/status.json?t=" + Date.now(), { cache: "no-store" }).then((r) => r.json()).then((j) => {
    S = j; S.sets.forEach((s) => (setById[s.id] = s)); header(); route(); loadItems();
  }).catch((e) => { app.innerHTML = `<p class="pad">Couldn't load data: ${esc(e)}</p>`; });
})();
