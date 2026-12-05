(function () {
  "use strict";
  const TZ = "America/Denver";
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const safeUrl = (u) => (/^https:\/\//i.test(u || "") ? u : "#");
  const fmt = (iso) => {
    if (!iso) return "—";
    const d = new Date(iso);
    return d.toLocaleString("en-US", { timeZone: TZ, month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) + " MT";
  };
  const ago = (iso) => {
    const m = Math.round((Date.now() - new Date(iso)) / 60000);
    if (m < 1) return "just now";
    if (m < 60) return m + " min ago";
    const h = Math.round(m / 60);
    return h < 48 ? h + " hr ago" : Math.round(h / 24) + " days ago";
  };
  const money = (x) => (x == null ? "?" : "$" + Number(x).toFixed(2));
  let DATA = null;

  function itemRow(i) {
    const tier = i.tier === "near_msrp" ? '<span class="pill near">near MSRP</span>' : i.tier === "markup" ? '<span class="pill markup">above MSRP</span>' : '<span class="pill unk">MSRP n/a</span>';
    const stock = i.available ? '<span class="pill in">In stock</span>' : '<span class="pill out">Sold out</span>';
    const msrp = i.msrp ? `<span>ref MSRP ${money(i.msrp)}</span>` : "";
    return `<div class="item">
      <a class="t" href="${esc(safeUrl(i.url))}" target="_blank" rel="noopener">${esc(i.title)}</a>
      <div class="price">${money(i.price)}</div>
      <div class="meta">${stock}${tier}${i.preorder ? '<span class="pill unk">preorder</span>' : ""}<span><b>${esc(i.shop_name)}</b> · ${esc(i.region)}</span>${msrp}${i.stale ? '<span class="pill warn">stale – shop unreachable</span>' : ""}</div>
      <div class="meta" style="justify-content:flex-end">${esc(i.type)}</div>
    </div>`;
  }

  function block(title, list) {
    if (!list.length) return "";
    return `<h3>${esc(title)} (${list.length})</h3>` + list.map(itemRow).join("");
  }
  function fold(title, list, open) {
    if (!list.length) return "";
    return `<details class="grp"${open ? " open" : ""}><summary>${esc(title)} (${list.length}) — cheapest ${money(list[0].price)}</summary>${list.map(itemRow).join("")}</details>`;
  }

  function renderLines() {
    const showSold = $("showSold").checked;
    const q = $("q").value.trim().toLowerCase();
    const match = (i) => !q || (i.title + " " + i.shop_name + " " + i.type).toLowerCase().includes(q);
    const byPrice = (a, b) => a.price - b.price;
    let html = "";
    for (const line of DATA.lines) {
      const all = DATA.items.filter((i) => i.line === line.id && match(i));
      const inS = all.filter((i) => i.available).sort(byPrice);
      const sold = all.filter((i) => !i.available).sort(byPrice);
      const near = inS.filter((i) => i.tier === "near_msrp");
      const unk = inS.filter((i) => i.tier === "unknown");
      const mk = inS.filter((i) => i.tier === "markup");
      let body = block("Retail — at or near MSRP, in stock", near) || '<p class="empty">Nothing in stock near MSRP right now.</p>';
      body += fold("In stock, MSRP not known", unk, !!q);
      body += fold("In stock, above MSRP (marked up)", mk, !!q);
      if (showSold) body += fold("Sold out", sold, true);
      else if (sold.length) body += `<p class="empty">${sold.length} sold-out listing(s) hidden.</p>`;
      html += `<section class="card" id="line-${esc(line.id)}"><h2>${esc(line.name)}</h2>${body}</section>`;
    }
    $("lines").innerHTML = html;
  }

  function render() {
    const d = DATA;
    const okCount = d.sources.filter((s) => s.ok).length;
    const stale = Date.now() - new Date(d.last_checked) > 3 * 3600 * 1000;
    $("status").innerHTML = `<span>Last checked: <b>${fmt(d.last_checked)}</b> (${ago(d.last_checked)})</span>
      <span>Last change: <b>${fmt(d.last_data_change)}</b></span>
      <span>Sources working: <b>${okCount}/${d.sources.length}</b></span>
      ${stale ? '<span class="pill warn">Checker hasn\'t run in 3+ hours</span>' : '<span class="pill in">Auto-checking hourly</span>'}`;

    // Hot box: open raffles + possible drawings
    const hot = [];
    d.raffles.filter((r) => r.state === "open").forEach((r) => hot.push(`<li><span class="pill open">Raffle open</span> <a href="${esc(safeUrl(r.url))}" target="_blank" rel="noopener">${esc(r.shop_name)}: ${esc(r.title)}</a></li>`));
    d.drawings.filter((x) => x.state === "possible").forEach((x) => hot.push(`<li><span class="pill open">Check now</span> <a href="${esc(safeUrl(x.url))}" target="_blank" rel="noopener">${esc(x.name)}</a> — ${esc(x.detail)}</li>`));
    $("hot").innerHTML = hot.length ? `<section class="card hot"><h2>Act now</h2><ul>${hot.join("")}</ul></section>` : "";

    $("jump").innerHTML = d.lines.map((l) => `<a href="#line-${esc(l.id)}">${esc(l.name)}</a>`).join("") + '<a href="#local">Local raffles</a><a href="#drawings-h">Drawings</a><a href="#changes">Changes</a>';
    renderLines();

    const names = Object.fromEntries(d.lines.map((l) => [l.id, l.name]));
    $("raffles").innerHTML = d.raffles.length ? d.raffles.map((r) => `<div class="item">
        <a class="t" href="${esc(safeUrl(r.url))}" target="_blank" rel="noopener">${esc(r.title)}</a>
        <div>${r.state === "open" ? '<span class="pill open">OPEN</span>' : r.state === "closed" ? '<span class="pill closed">Closed</span>' : '<span class="pill warn">Unknown</span>'}</div>
        <div class="meta"><b>${esc(r.shop_name)}</b> · ${esc(r.region)} · ${esc((r.lines || []).map((x) => names[x] || x).join(", ") || "Pokémon (set not named)")}${r.on_page_now ? " · listed on shop page now" : " · not on shop page now"}</div>
      </div>`).join("") : '<p class="empty">No Pokémon raffle forms found on local shop pages.</p>';
    $("raffles").innerHTML += '<p class="empty">Watched: Gamers Asylum (Ogden) pages for Google Form raffle links. Enter yourself through the form; pickup and payment rules are on the form.</p>';

    $("drawings").innerHTML = d.drawings.map((x) => {
      const pill = x.state === "possible" ? '<span class="pill open">Check now</span>' : x.state === "none" ? '<span class="pill closed">Nothing for your sets</span>' : '<span class="pill warn">Couldn\'t check automatically</span>';
      return `<div class="item"><a class="t" href="${esc(safeUrl(x.url))}" target="_blank" rel="noopener">${esc(x.name)}</a><div>${pill}</div><div class="meta">${esc(x.detail)}</div></div>`;
    }).join("");

    const hist = d.history.slice(0, 60);
    $("history").innerHTML = hist.length ? hist.map((h) => `<li><span class="ts">${fmt(h.ts)}</span><br>${h.url ? `<a href="${esc(safeUrl(h.url))}" target="_blank" rel="noopener">${esc(h.title)}</a>` : esc(h.title)} — ${esc(h.text)}</li>`).join("") : '<li class="empty">No changes yet.</li>';

    $("sources").innerHTML = d.sources.map((s) => `<div class="src"><span>${s.ok ? "✅" : "⚠️"} <a href="${esc(safeUrl(s.url))}" target="_blank" rel="noopener">${esc(s.name)}</a></span><span class="meta">${esc(s.detail)}</span></div>`).join("");
  }

  ["showSold"].forEach((id) => $(id).addEventListener("change", renderLines));
  $("q").addEventListener("input", renderLines);

  fetch("data/status.json?t=" + Date.now(), { cache: "no-store" })
    .then((r) => r.json())
    .then((j) => { DATA = j; render(); })
    .catch((e) => { $("status").textContent = "Couldn't load data: " + e; });
})();
