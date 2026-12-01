"use strict";
// Dashboard statyczny: czyta data/data.json. Teksty ze sklepów wstawiamy wyłącznie przez textContent (bez innerHTML).
const SLOT_PL = { gpu: "GPU", cpu: "CPU", mb: "Płyta główna", ram: "RAM", psu: "Zasilacz", cooler: "Chłodzenie CPU", ssd: "SSD", case: "Obudowa" };
// Kolejność logiczna: rdzeń (GPU, CPU) -> platforma -> zasilanie i chłodzenie -> dyski i obudowa
const SECTIONS = [
  { name: "Rdzeń", slots: ["gpu", "cpu"], core: true },
  { name: "Platforma", slots: ["mb", "ram"] },
  { name: "Zasilanie i chłodzenie", slots: ["psu", "cooler"] },
  { name: "Dyski i obudowa", slots: ["ssd", "case"] },
];
const SLOTS = SECTIONS.flatMap((s) => s.slots);

const nf = new Intl.NumberFormat("pl-PL", { maximumFractionDigits: 0 });
const zl = (v) => (v == null ? "-" : nf.format(v) + " zł");
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null) continue;
    if (k === "class") el.className = v;
    else if (k === "href") { if (/^https?:\/\//.test(v)) { el.href = v; el.target = "_blank"; el.rel = "noopener noreferrer"; } }
    else el.setAttribute(k, v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  return el;
}
const badge = (text, cls) => h("span", { class: "badge " + (cls || "") }, text);
const clBadge = (cl) => (cl == null ? null : badge("CL" + cl, cl <= 30 ? "cl-good" : cl <= 34 ? "cl-mid" : "cl-base"));

function extra(o) {
  const bits = [];
  if (o.speed_mts) bits.push(o.speed_mts + " MT/s");
  if (o.watts) bits.push(o.watts + " W");
  return bits.join(", ");
}
function sourceBadge(o) {
  if (o.source === "skapiec") return badge("cena z porównywarki", "warn");
  return o.source === "manual" ? badge("ręcznie, sprawdzone " + (o.checked || "?"), "warn") : null;
}
function codeBadge(o) {
  if (!o.code) return null;
  if (o.code_source === "shop") return badge("kod " + o.code + " → " + zl(o.price_with_code), "ok");
  return badge("kod " + o.code + " (niezweryfikowany)", "warn");
}
const budgetText = (diff) => (diff == null ? null : diff >= 0 ? "mieści się, zostaje " + zl(diff) : "przekracza budżet o " + zl(-diff));
// Cel (np. 8000 zł) i limit maksymalny (np. 8500 zł)
function budgetStatus(cost, d) {
  const target = d.recommendation && d.recommendation.target ? d.recommendation.target : d.budget;
  if (cost <= target) return { cls: "ok", text: "w celu " + zl(target) + " (zostaje " + zl(target - cost) + ")" };
  if (cost <= d.budget) return { cls: "warn", text: "powyżej celu o " + zl(cost - target) + ", w limicie " + zl(d.budget) + " (zostaje " + zl(d.budget - cost) + ")" };
  return { cls: "bad", text: "przekracza limit " + zl(d.budget) + " o " + zl(cost - d.budget) };
}

/* ---------- Zestawy ---------- */
function renderBuilds(d) {
  const root = document.getElementById("tab-builds");
  root.replaceChildren();
  const rec = d.recommendation || {};
  const pick = d.builds.find((b) => b.id === rec.pick);
  if (pick) {
    const st = budgetStatus(pick.cost, d);
    const label = rec.in_target ? "Rekomendacja: najmocniejsze GPU w celu " + zl(rec.target)
      : rec.in_budget ? "Rekomendacja: powyżej celu " + zl(rec.target) + ", ale w limicie " + zl(d.budget)
      : "Nic nie mieści się w limicie " + zl(d.budget) + ", najbliższy wariant";
    root.append(h("div", { class: "hero" + (rec.in_target ? "" : " warn") },
      h("div", { class: "label" }, label),
      h("h2", {}, "Wariant " + pick.id + ": " + pick.gpu_label + " + " + pick.cpu_label),
      h("div", { class: "row" },
        h("div", {}, h("div", { class: "big" }, zl(pick.cost)), h("div", { class: "diff " + st.cls }, st.text)),
        h("div", { class: "muted" }, "Koszt = tańsza z metod: suma najtańszych części albo koszyk w jednym sklepie")),
      h("div", { class: "core" }, ["gpu", "cpu", "mb", "ram"].filter((s) => pick.parts[s]).map((s) => {
        const o = pick.parts[s];
        return h("div", { class: "pill" }, h("span", { class: "muted" }, SLOT_PL[s] + ": "), h("b", {}, zl(o.price_effective)), " " + o.shop + " ", s === "ram" ? clBadge(o.cl) : null);
      }))));
  } else {
    root.append(h("div", { class: "hero warn" }, h("div", { class: "label" }, "Brak kompletnego wariantu"),
      h("p", {}, "Żaden wariant nie ma jeszcze ofert dla wszystkich części. Sprawdź zakładki „Sklepy” i „Do weryfikacji”.")));
  }

  const topBuilds = d.builds.filter((b) => b.top);
  const rest = d.builds.filter((b) => !b.top);
  root.append(h("h2", {}, "Najlepsze zestawy w limicie " + zl(d.budget) + " (maks. 5, od najmocniejszego GPU)"));
  const cards = h("div", { class: "cards" });
  const addCard = (b, cards) => {
    const pct = Math.min(100, Math.round((b.cost / b.budget) * 100));
    const st = b.complete ? budgetStatus(b.cost, d) : null;
    const targetPct = Math.round(((d.recommendation && d.recommendation.target ? d.recommendation.target : d.budget) / b.budget) * 100);
    const rows = (slots, core) => slots.map((s) => {
      const o = b.parts[s];
      const name = s === "gpu" ? b.gpu_label : s === "cpu" ? b.cpu_label : null;
      return h("tr", { class: core ? "core-row" : "" },
        h("td", { class: "slot" }, SLOT_PL[s]),
        o ? h("td", {}, h("a", { href: o.url }, (name && core ? name + " " : "") + o.title.slice(0, 54)), " ", s === "ram" ? clBadge(o.cl) : null, codeBadge(o), sourceBadge(o),
            h("div", { class: "muted" }, o.shop + (extra(o) ? " · " + extra(o) : "")))
          : h("td", { class: "muted" }, "brak oferty"),
        h("td", { class: "num" }, o ? zl(o.price_effective) : "-"));
    });
    cards.append(h("div", { class: "card" + (b.recommended ? " rec" : "") },
      h("header", {},
        h("div", {}, h("h3", {}, "Wariant " + b.id + " · " + b.gpu_label + " + " + b.cpu_label),
          h("div", { class: "sub" }, "zasilacz min. " + b.min_psu_watts + " W")),
        b.recommended ? badge("wybrany", "acc") : null),
      h("div", {}, h("span", { class: "total" }, zl(b.cost)), " ",
        b.complete ? h("span", { class: "diff " + st.cls }, st.text) : h("span", { class: "diff bad" }, "niekompletny, brak: " + b.missing.map((s) => SLOT_PL[s]).join(", "))),
      h("div", { class: "bar" }, h("i", { class: b.cost > b.budget ? "over" : b.cost > (d.recommendation.target || b.budget) ? "mid" : "", style: "width:" + pct + "%" }), h("span", { class: "mark", style: "left:" + targetPct + "%" })),
      b.basket ? h("div", { class: "basket muted" }, "Koszyk w jednym sklepie: ", h("b", {}, b.basket.shop), " " + zl(b.basket.total), " · suma części (dostawa przy każdej): " + zl(b.total)) : null,
      SECTIONS.map((sec) => h("div", { class: "section" }, h("div", { class: "sh" }, sec.name), h("table", {}, h("tbody", {}, rows(sec.slots, sec.core))))),
      b.errors.length ? h("ul", { class: "notes errors" }, b.errors.map((e) => h("li", {}, e))) : null,
      b.warnings.length ? h("ul", { class: "notes warnings" }, [...new Set(b.warnings)].slice(0, 5).map((e) => h("li", {}, e))) : null));
  };
  if (topBuilds.length) topBuilds.forEach((b) => addCard(b, cards));
  else cards.append(h("p", { class: "muted" }, "Dziś żaden kompletny zestaw nie mieści się w limicie " + zl(d.budget) + "."));
  root.append(cards);
  if (rest.length) {
    const more = h("div", { class: "cards" });
    rest.forEach((b) => addCard(b, more));
    root.append(h("details", { class: "rest" }, h("summary", {}, "Pozostałe warianty: niekompletne albo ponad limit (" + rest.length + ")"), more));
  }
}

/* ---------- Części ---------- */
function drawChart(canvas, series, threshold) {
  const ctx = canvas.getContext("2d");
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth, hgt = canvas.clientHeight;
  canvas.width = w * dpr; canvas.height = hgt * dpr; ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, w, hgt);
  const css = getComputedStyle(document.body);
  const muted = css.getPropertyValue("--muted").trim(), acc = css.getPropertyValue("--acc").trim();
  if (series.length < 2) {
    ctx.fillStyle = muted; ctx.font = "13px system-ui";
    ctx.fillText(series.length ? "Za mało danych na wykres (jeden dzień: " + zl(series[0].p) + ")" : "Brak historii cen", 16, 28);
    return;
  }
  const vals = series.map((s) => s.p).concat(threshold ? [threshold] : []);
  const min = Math.min(...vals), max = Math.max(...vals), pad = (max - min) * 0.12 || max * 0.05;
  const lo = min - pad, hi = max + pad, L = 62, R = 14, T = 14, B = 26;
  const x = (i) => L + (i / (series.length - 1)) * (w - L - R);
  const y = (v) => T + (1 - (v - lo) / (hi - lo)) * (hgt - T - B);
  ctx.font = "11px system-ui"; ctx.fillStyle = muted; ctx.strokeStyle = muted;
  ctx.globalAlpha = 0.25;
  for (let i = 0; i <= 3; i++) { const v = lo + ((hi - lo) * i) / 3; ctx.beginPath(); ctx.moveTo(L, y(v)); ctx.lineTo(w - R, y(v)); ctx.stroke(); }
  ctx.globalAlpha = 1;
  for (let i = 0; i <= 3; i++) { const v = lo + ((hi - lo) * i) / 3; ctx.fillText(nf.format(v) + " zł", 6, y(v) + 4); }
  ctx.fillText(series[0].d, L, hgt - 8); ctx.fillText(series[series.length - 1].d, w - R - 62, hgt - 8);
  if (threshold) { ctx.strokeStyle = "#fbbf24"; ctx.setLineDash([5, 4]); ctx.beginPath(); ctx.moveTo(L, y(threshold)); ctx.lineTo(w - R, y(threshold)); ctx.stroke(); ctx.setLineDash([]); }
  ctx.strokeStyle = acc; ctx.lineWidth = 2.2; ctx.beginPath();
  series.forEach((s, i) => (i ? ctx.lineTo(x(i), y(s.p)) : ctx.moveTo(x(i), y(s.p)))); ctx.stroke();
  ctx.fillStyle = acc; series.forEach((s, i) => { ctx.beginPath(); ctx.arc(x(i), y(s.p), 2.8, 0, 7); ctx.fill(); });
}

let partsState = { slot: "gpu", group: null };
function renderParts(d) {
  const root = document.getElementById("tab-parts");
  root.replaceChildren();
  const nav = h("div", { class: "slotnav" });
  SECTIONS.forEach((sec, si) => {
    if (si) nav.append(h("span", { class: "sep" }));
    sec.slots.forEach((s) => nav.append(h("button", { "data-slot": s, class: s === partsState.slot ? "active" : "" }, SLOT_PL[s])));
  });
  const grpRow = h("div", { class: "slotnav" });
  const body = h("div", {});
  root.append(nav, grpRow, body);

  const show = () => {
    const s = d.slots.find((x) => x.slot === partsState.slot);
    nav.querySelectorAll("button").forEach((b) => b.classList.toggle("active", b.dataset.slot === partsState.slot));
    if (!s.groups.find((g) => g.key === partsState.group)) partsState.group = s.groups[0].key;
    grpRow.replaceChildren(...(s.groups.length > 1 ? s.groups.map((g) => h("button", { "data-g": g.key, class: g.key === partsState.group ? "active" : "" }, g.label)) : []));
    grpRow.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => { partsState.group = b.dataset.g; show(); }));
    const g = s.groups.find((x) => x.key === partsState.group);
    const canvas = h("canvas", {});
    const minCl = Math.min(...g.offers.map((o) => (o.cl == null ? 99 : o.cl)));
    const isRam = s.slot === "ram";
    const rows = g.offers.map((o, i) => h("tr", { class: i === 0 ? "best" : "" },
      h("td", {}, i === 0 ? badge("wybrana", "ok") : null, o.shop),
      h("td", {}, h("a", { href: o.url }, o.title.slice(0, 78)), " ", codeBadge(o), sourceBadge(o), o.suspicious_promo ? badge("podejrzana promocja", "bad") : null,
        extra(o) ? h("div", { class: "muted" }, extra(o)) : null),
      isRam ? h("td", {}, clBadge(o.cl), o.cl != null && o.cl === minCl && g.offers.length > 1 ? badge("najniższe CL", "ok") : null) : null,
      h("td", { class: "num" }, zl(o.price_list)),
      h("td", { class: "num" }, o.lowest_30d ? zl(o.lowest_30d) : "-"),
      h("td", { class: "num" }, h("b", {}, zl(o.price_effective)), o.shipping_estimated ? badge("dostawa?", "warn") : null)));
    body.replaceChildren(...[
      h("h2", {}, SLOT_PL[s.slot] + (s.mode === "model" ? " · " + g.label : "")),
      h("div", { class: "req" }, h("b", {}, "Wymagania: "), s.requirements),
      h("div", { class: "muted" }, "Historia dziennego minimum ceny efektywnej (cena + najtańsza dostawa)" + (g.threshold ? "; linia przerywana = Twój próg " + zl(g.threshold) : "")),
      canvas,
      g.offers.length
        ? h("div", { class: "tablebox" }, h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Sklep"), h("th", {}, "Oferta"), isRam ? h("th", {}, "CL") : null,
            h("th", { class: "num" }, "Katalogowa"), h("th", { class: "num" }, "Omnibus 30 dni"), h("th", { class: "num" }, "Efektywna"))), h("tbody", {}, rows)))
        : h("p", {}, "Brak aktualnych ofert spełniających wymagania."),
    ].filter(Boolean));
    drawChart(canvas, g.history, g.threshold);
  };
  nav.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => { partsState.slot = b.dataset.slot; show(); }));
  show();
}

/* ---------- Do weryfikacji i sklepy ---------- */
function renderReview(d) {
  const root = document.getElementById("tab-review");
  root.replaceChildren(h("p", { class: "muted" }, "Oferty, którym brakuje danych w tytule lub opisie (np. CL, EXPO, ATX 3.1, format płyty). Nie trafiają do rankingu, dopóki ich nie sprawdzisz. Pokazuję do 100 najtańszych."));
  if (!d.review.length) { root.append(h("p", {}, "Brak ofert do weryfikacji.")); return; }
  root.append(h("div", { class: "tablebox" }, h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Sklep"), h("th", {}, "Oferta"), h("th", {}, "Czego brakuje"), h("th", { class: "num" }, "Cena"))),
    h("tbody", {}, d.review.map((o) => h("tr", {}, h("td", {}, o.shop), h("td", {}, h("a", { href: o.url }, o.title.slice(0, 90))), h("td", { class: "muted" }, o.missing), h("td", { class: "num" }, zl(o.price_effective))))))));
}

function renderShops(d) {
  const root = document.getElementById("tab-shops");
  root.replaceChildren(h("p", { class: "muted" }, "Status ostatniego przebiegu: liczba ofert (ok + do weryfikacji) albo problem ze sklepem."));
  const shops = [...new Set(d.status.map((s) => s.shop))];
  const head = h("tr", {}, h("th", {}, "Sklep"), SLOTS.map((s) => h("th", {}, SLOT_PL[s])));
  const rows = shops.map((shop) => h("tr", {}, h("td", {}, shop), SLOTS.map((slot) => {
    const s = d.status.find((x) => x.shop === shop && x.slot === slot);
    return !s ? h("td", {}, "") : h("td", { class: "st-" + s.status, title: s.note || "" }, s.status === "ok" || s.status === "partial" ? String(s.n) + (s.status === "partial" ? " (częśc.)" : "") : s.status);
  })));
  root.append(h("div", { class: "tablebox" }, h("table", { class: "matrix" }, h("thead", {}, head), h("tbody", {}, rows))));
  if (d.disabled_shops.length) root.append(h("h2", {}, "Pominięte sklepy"), h("ul", {}, d.disabled_shops.map((s) => h("li", {}, h("b", {}, s.shop), ": ", s.reason))));
  if (d.coupons.length) {
    root.append(h("h2", {}, "Kody z Pepper.pl (niezweryfikowane)"), h("div", { class: "tablebox" }, h("table", {}, h("tbody", {}, d.coupons.map((c) =>
      h("tr", {}, h("td", {}, c.shop), h("td", {}, h("b", {}, c.code)), h("td", {}, h("a", { href: c.url }, c.title)), h("td", { class: "muted" }, c.valid_until ? "do " + c.valid_until : "")))))));
  }
}

async function main() {
  const meta = document.getElementById("meta");
  let d;
  try {
    d = await (await fetch("data/data.json", { cache: "no-store" })).json();
  } catch (e) {
    meta.textContent = "Brak danych (data/data.json). Uruchom: python -m gpubot run (albo export)";
    return;
  }
  const when = d.last_run ? new Date(d.last_run) : null;
  meta.textContent = "Ostatni przebieg: " + (when ? when.toLocaleString("pl-PL") : "brak") + " · budżet " + zl(d.budget);
  document.getElementById("review-count").textContent = d.review.length ? (d.review.length >= 100 ? "100+" : String(d.review.length)) : "";
  renderBuilds(d); renderParts(d); renderReview(d); renderShops(d);
  document.querySelectorAll("#tabs button").forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll("#tabs button").forEach((x) => x.classList.toggle("active", x === b));
    document.querySelectorAll("main > section").forEach((s) => (s.hidden = s.id !== "tab-" + b.dataset.tab));
    if (b.dataset.tab === "parts") renderParts(d);
  }));
}
main();
