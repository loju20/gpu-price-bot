"use strict";
// Dashboard statyczny: czyta data/data.json. Wszystkie teksty ze sklepów wstawiamy przez textContent (bez innerHTML).
const SLOT_PL = { gpu: "GPU", cpu: "CPU", mb: "Płyta główna", ram: "RAM", ssd: "SSD", psu: "Zasilacz", cooler: "Chłodzenie CPU", case: "Obudowa" };
const SLOTS = Object.keys(SLOT_PL);

const zl = (v) => (v == null ? "-" : new Intl.NumberFormat("pl-PL", { maximumFractionDigits: 0 }).format(v) + " zł");
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") el.className = v;
    else if (k === "href") { if (/^https?:\/\//.test(v)) { el.href = v; el.target = "_blank"; el.rel = "noopener noreferrer"; } }
    else el.setAttribute(k, v);
  }
  for (const kid of kids.flat()) if (kid != null) el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  return el;
}
const badge = (text, cls) => h("span", { class: "badge " + (cls || "") }, text);

function offerExtra(o) {
  const bits = [];
  if (o.cl) bits.push("CL" + o.cl);
  if (o.speed_mts) bits.push(o.speed_mts + " MT/s");
  if (o.watts) bits.push(o.watts + " W");
  return bits.join(", ");
}
function codeBadge(o) {
  if (!o.code) return null;
  if (o.code_source === "shop") return badge("kod " + o.code + " → " + zl(o.price_with_code), "ok");
  return badge("kod " + o.code + " (niezweryfikowany)", "warn");
}

function renderBuilds(d) {
  const root = document.getElementById("tab-builds");
  root.replaceChildren();
  const cards = h("div", { class: "cards" });
  for (const b of d.builds) {
    const pct = Math.min(100, Math.round((b.total / b.budget) * 100));
    const diffEl = b.budget_diff == null
      ? h("span", { class: "diff bad" }, "niekompletny (brak: " + b.missing.map((s) => SLOT_PL[s]).join(", ") + ")")
      : h("span", { class: "diff " + (b.budget_diff >= 0 ? "ok" : "bad") }, (b.budget_diff >= 0 ? "mieści się, zostaje " : "przekroczony o ") + zl(Math.abs(b.budget_diff)));
    const rows = SLOTS.map((s) => {
      const o = b.parts[s];
      return h("tr", {}, h("td", {}, SLOT_PL[s]),
        o ? h("td", {}, h("a", { href: o.url }, o.title.slice(0, 60)), " ", codeBadge(o)) : h("td", {}, "brak oferty"),
        h("td", {}, o ? o.shop + (offerExtra(o) ? " · " + offerExtra(o) : "") : ""),
        h("td", { class: "num" }, o ? zl(o.price_effective) : "-"));
    });
    const card = h("div", { class: "card" },
      h("h3", {}, "Wariant " + b.id + ": " + b.gpu + " + " + b.cpu),
      h("div", { class: "total" }, zl(b.total)), diffEl,
      h("div", { class: "bar" }, h("i", { class: b.total > b.budget ? "over" : "", style: "width:" + pct + "%" })),
      h("p", { class: "muted" }, "Budżet " + zl(b.budget) + " · zasilacz min. " + b.min_psu_watts + " W · suma liczy dostawę przy każdej części"),
      b.basket ? h("p", {}, "Koszyk w jednym sklepie (", h("b", {}, b.basket.shop), "): ", h("b", {}, zl(b.basket.total)),
        b.basket.diff != null ? " (" + (b.basket.diff >= 0 ? "zostaje " : "brakuje ") + zl(Math.abs(b.basket.diff)) + ")" : "") : null,
      h("table", {}, h("tbody", {}, rows)),
      b.errors.length ? h("ul", { class: "errors" }, b.errors.map((e) => h("li", {}, e))) : null,
      b.warnings.length ? h("ul", { class: "warnings" }, [...new Set(b.warnings)].slice(0, 6).map((e) => h("li", {}, e))) : null);
    cards.append(card);
  }
  root.append(cards);
}

function drawChart(canvas, series, threshold) {
  const ctx = canvas.getContext("2d");
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth, hgt = canvas.clientHeight;
  canvas.width = w * dpr; canvas.height = hgt * dpr; ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, w, hgt);
  const css = getComputedStyle(document.body);
  const muted = css.getPropertyValue("--muted"), acc = css.getPropertyValue("--acc");
  if (series.length < 2) {
    ctx.fillStyle = muted; ctx.font = "13px system-ui";
    ctx.fillText(series.length ? "Za mało danych na wykres (jeden dzień: " + zl(series[0].p) + ")" : "Brak historii", 14, 24);
    return;
  }
  const vals = series.map((s) => s.p).concat(threshold ? [threshold] : []);
  const min = Math.min(...vals), max = Math.max(...vals), pad = (max - min) * 0.1 || max * 0.05;
  const lo = min - pad, hi = max + pad, L = 56, R = 12, T = 12, B = 24;
  const x = (i) => L + (i / (series.length - 1)) * (w - L - R);
  const y = (v) => T + (1 - (v - lo) / (hi - lo)) * (hgt - T - B);
  ctx.strokeStyle = muted; ctx.fillStyle = muted; ctx.font = "11px system-ui"; ctx.globalAlpha = 0.5;
  for (let i = 0; i <= 3; i++) { const v = lo + ((hi - lo) * i) / 3; ctx.beginPath(); ctx.moveTo(L, y(v)); ctx.lineTo(w - R, y(v)); ctx.stroke(); }
  ctx.globalAlpha = 1;
  for (let i = 0; i <= 3; i++) { const v = lo + ((hi - lo) * i) / 3; ctx.fillText(Math.round(v) + " zł", 4, y(v) + 4); }
  ctx.fillText(series[0].d, L, hgt - 6); ctx.fillText(series[series.length - 1].d, w - R - 62, hgt - 6);
  if (threshold) { ctx.strokeStyle = "#f39c12"; ctx.setLineDash([5, 4]); ctx.beginPath(); ctx.moveTo(L, y(threshold)); ctx.lineTo(w - R, y(threshold)); ctx.stroke(); ctx.setLineDash([]); }
  ctx.strokeStyle = acc; ctx.lineWidth = 2; ctx.beginPath();
  series.forEach((s, i) => (i ? ctx.lineTo(x(i), y(s.p)) : ctx.moveTo(x(i), y(s.p)))); ctx.stroke();
  ctx.fillStyle = acc; series.forEach((s, i) => { ctx.beginPath(); ctx.arc(x(i), y(s.p), 2.5, 0, 7); ctx.fill(); });
}

function renderParts(d) {
  const root = document.getElementById("tab-parts");
  root.replaceChildren();
  const slotSel = h("select", {}, d.slots.map((s) => h("option", { value: s.slot }, SLOT_PL[s.slot])));
  const grpSel = h("select", {});
  const body = h("div", {});
  root.append(h("div", { class: "row" }, slotSel, grpSel), body);
  const fillGroups = () => {
    const s = d.slots.find((x) => x.slot === slotSel.value);
    grpSel.replaceChildren(...s.groups.map((g) => h("option", { value: g.key }, g.label)));
    grpSel.style.display = s.groups.length > 1 ? "" : "none";
    show();
  };
  const show = () => {
    const s = d.slots.find((x) => x.slot === slotSel.value);
    const g = s.groups.find((x) => x.key === grpSel.value) || s.groups[0];
    const canvas = h("canvas", {});
    const rows = g.offers.map((o, i) => h("tr", {},
      h("td", {}, i === 0 ? badge("najlepsza", "ok") : null, o.shop),
      h("td", {}, h("a", { href: o.url }, o.title.slice(0, 80)), " ", codeBadge(o), o.suspicious_promo ? badge("podejrzana promocja", "bad") : null),
      h("td", {}, offerExtra(o)),
      h("td", { class: "num" }, zl(o.price_list)),
      h("td", { class: "num" }, o.lowest_30d ? zl(o.lowest_30d) : "-"),
      h("td", { class: "num" }, h("b", {}, zl(o.price_effective)), o.shipping_estimated ? badge("dostawa?", "warn") : null)));
    body.replaceChildren(...[
      h("h2", {}, SLOT_PL[s.slot] + (s.mode === "model" ? " · " + g.label : "")),
      s.max_price != null ? h("p", { class: "muted" }, "Limit ceny w rankingu: " + zl(s.max_price)) : null,
      h("p", { class: "muted" }, "Historia dziennego minimum ceny efektywnej (cena + najtańsza dostawa)" + (g.threshold ? "; linia przerywana = Twój próg " + zl(g.threshold) : "")),
      canvas,
      g.offers.length ? h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Sklep"), h("th", {}, "Oferta"), h("th", {}, "Parametry"),
        h("th", { class: "num" }, "Katalogowa"), h("th", { class: "num" }, "Omnibus 30 dni"), h("th", { class: "num" }, "Efektywna"))), h("tbody", {}, rows))
        : h("p", {}, "Brak aktualnych ofert spełniających wymagania.")].filter(Boolean));
    drawChart(canvas, g.history, g.threshold);
  };
  slotSel.addEventListener("change", fillGroups);
  grpSel.addEventListener("change", show);
  fillGroups();
  window.addEventListener("resize", show);
}

function renderReview(d) {
  const root = document.getElementById("tab-review");
  root.replaceChildren(h("p", { class: "muted" }, "Oferty, którym brakuje danych w tytule/opisie (np. CL, ATX 3.1, odczyt SSD). Nie trafiają do rankingu, dopóki ich nie sprawdzisz."));
  if (!d.review.length) { root.append(h("p", {}, "Brak ofert do weryfikacji.")); return; }
  root.append(h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Sklep"), h("th", {}, "Oferta"), h("th", {}, "Czego brakuje"), h("th", { class: "num" }, "Cena"))),
    h("tbody", {}, d.review.map((o) => h("tr", {}, h("td", {}, o.shop), h("td", {}, h("a", { href: o.url }, o.title.slice(0, 90))), h("td", {}, o.missing), h("td", { class: "num" }, zl(o.price_effective)))))));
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
  root.append(h("table", { class: "matrix" }, h("thead", {}, head), h("tbody", {}, rows)));
  if (d.disabled_shops.length) {
    root.append(h("h2", {}, "Pominięte sklepy"), h("ul", {}, d.disabled_shops.map((s) => h("li", {}, h("b", {}, s.shop), ": ", s.reason))));
  }
  if (d.coupons.length) {
    root.append(h("h2", {}, "Kody z Pepper.pl (niezweryfikowane)"), h("table", {}, h("tbody", {}, d.coupons.map((c) =>
      h("tr", {}, h("td", {}, c.shop), h("td", {}, c.code), h("td", {}, h("a", { href: c.url }, c.title)), h("td", {}, c.valid_until ? "do " + c.valid_until : ""))))));
  }
}

async function main() {
  const meta = document.getElementById("meta");
  let d;
  try {
    const r = await fetch("data/data.json", { cache: "no-store" });
    d = await r.json();
  } catch (e) {
    meta.textContent = "Brak danych (data/data.json). Uruchom: python -m gpubot export";
    return;
  }
  const when = d.last_run ? new Date(d.last_run) : null;
  meta.textContent = "Ostatni przebieg: " + (when ? when.toLocaleString("pl-PL") : "brak") + " · budżet " + zl(d.budget);
  renderBuilds(d); renderParts(d); renderReview(d); renderShops(d);
  document.querySelectorAll("#tabs button").forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll("#tabs button").forEach((x) => x.classList.toggle("active", x === b));
    document.querySelectorAll("main > section").forEach((s) => (s.hidden = s.id !== "tab-" + b.dataset.tab));
    if (b.dataset.tab === "parts") renderParts(d);
  }));
}
main();
