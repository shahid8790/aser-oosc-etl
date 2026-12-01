/* ASER out-of-school dashboard. Reads window.ASER_DATA (written by 11_export_dashboard_data.py).
   Every title, figure and finding is computed from the data, so it stays true after a refresh. */
(function () {
  "use strict";
  const D = window.ASER_DATA;
  if (!D) {
    document.querySelector("main").innerHTML =
      '<p style="padding:40px 0">No data found. Run <code>python 11_export_dashboard_data.py</code>, then reopen this page.</p>';
    return;
  }

  // ---------------------------------------------------------------- helpers
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const memo = {};
  const T = (name) => memo[name] || (memo[name] = D[name] ? D[name].rows.map((r) => Object.fromEntries(D[name].cols.map((c, i) => [c, r[i]]))) : []);
  const P = (v, d = 1) => (v == null || !isFinite(v) ? "–" : (v * 100).toFixed(d) + "%");
  const PP = (v, d = 1) => (v == null || !isFinite(v) ? "–" : (v > 0 ? "+" : "") + v.toFixed(d));
  const N = (v) => (v == null ? "–" : Number(v).toLocaleString("en-US"));
  const R = (o, n) => (n ? o / n : null);
  const SHORT = { "ISLAMABAD CAPITAL TERRITORY": "ICT", "KHYBER PAKHTUNKHWA": "KP", "AZAD JAMMU AND KASHMIR": "AJK", "GILGIT BALTISTAN": "GB" };
  const short = (p) => SHORT[String(p).toUpperCase()] || title(p);
  const title = (s) => String(s || "").toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase());
  const sum = (a, f) => a.reduce((t, r) => t + (+f(r) || 0), 0);
  const by = (a, f) => a.reduce((m, r) => ((m[f(r)] = m[f(r)] || []).push(r), m), {});
  const uniq = (a) => [...new Set(a)];
  function wilson(p, n) {
    if (!n || p == null) return [null, null];
    const z = 1.96, d = 1 + (z * z) / n, c = (p + (z * z) / (2 * n)) / d;
    const h = (z * Math.sqrt((p * (1 - p)) / n + (z * z) / (4 * n * n))) / d;
    return [Math.max(0, c - h), Math.min(1, c + h)];
  }
  const YEARS = D.meta.years, LAST = D.meta.latest_year, FIRST = D.meta.first_year;
  const CAUTION_LEARN = D.meta.learning_caution_years || [];
  const PAL = ["#2f6db5", "#e0115f", "#18804f", "#b86e00", "#8a4fbf", "#0e8a8a", "#7a5c2e", "#5b6478", "#c0122f"];
  const DIM = Object.fromEntries(T("dim_district").map((d) => [d.k, d]));
  const dname = (k) => (DIM[k] ? DIM[k].name : title(k));
  const dprov = (k) => (DIM[k] ? DIM[k].province : "");
  const opts = (sel, items, val) => { sel.innerHTML = items.map(([v, l]) => `<option value="${esc(v)}"${String(v) === String(val) ? " selected" : ""}>${esc(l)}</option>`).join(""); };

  // ---------------------------------------------------------------- tooltip
  const tip = $("tip");
  function showTip(e, html) {
    tip.innerHTML = html; tip.classList.add("on");
    const x = Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 8), y = Math.max(8, e.clientY - tip.offsetHeight - 12);
    tip.style.left = x + "px"; tip.style.top = y + "px";
  }
  const hideTip = () => tip.classList.remove("on");

  // ---------------------------------------------------------------- charts (SVG, drawn at real size)
  function mount(el, draw) {
    el._draw = draw;
    if (!el._ro) { el._ro = new ResizeObserver(() => el._draw && el._draw()); el._ro.observe(el); }
    draw();
  }
  function niceStep(v) {
    if (!(v > 0)) return 1;
    const e = Math.pow(10, Math.floor(Math.log10(v))), f = v / e;
    return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * e;
  }
  // axis maximum that is a round number of round steps (0, 10, 20, 30, 40 %)
  function niceMax(v) { const st = niceStep(v / 4); return Math.max(st, Math.ceil(v / st - 1e-9) * st); }
  function ticks(max, min = 0, step) { const st = step || niceStep((max - min) / 4), out = []; for (let v = min; v <= max + 1e-9; v += st) out.push(Math.abs(v) < 1e-12 ? 0 : v); return out; }
  function svgOpen(el) {
    const W = el.clientWidth, H = el.clientHeight;
    return W && H ? { W, H, small: W < 520 } : null;
  }

  // Line chart. o = {x, series:[{name,color,values,dash}], fmt, yMax, band:{from,to,label}, ends:true}
  function lineChart(el, o) {
    mount(el, () => {
      const s = svgOpen(el); if (!s) return;
      const { W, H, small } = s, xs = o.x, num = xs.every((v) => typeof v === "number");
      const m = { l: 46, r: o.ends === false ? 14 : small ? 64 : 118, t: 16, b: 30 };
      const vals = o.series.flatMap((d) => d.values).filter((v) => v != null && isFinite(v));
      const lo = Math.min(0, ...vals), hi = Math.max(...vals, 0.0001);
      const st = o.yMax ? niceStep(o.yMax / 4) : niceStep(((hi - lo) * 1.04) / 4);
      const yMin = lo < 0 ? Math.floor(lo / st) * st : 0, yMax = o.yMax ?? Math.max(st, Math.ceil((hi * 1.02) / st) * st);
      const fmt = o.fmt || ((v) => P(v, 0));
      const x0 = num ? Math.min(...xs) : 0, x1 = num ? Math.max(...xs) : xs.length - 1;
      const X = (v, i) => m.l + ((num ? v : i) - x0) / Math.max(1e-9, x1 - x0) * (W - m.l - m.r);
      const Y = (v) => m.t + (1 - (v - yMin) / (yMax - yMin)) * (H - m.t - m.b);
      let g = "";
      if (o.band && num) {
        const a = X(Math.max(o.band.from, x0)), b = X(Math.min(o.band.to, x1));
        g += `<rect x="${a}" y="${m.t}" width="${Math.max(0, b - a)}" height="${H - m.t - m.b}" style="fill:var(--panel)"/>`;
        g += `<text x="${(a + b) / 2}" y="${m.t + 14}" text-anchor="middle" class="tick">${esc(o.band.label)}</text>`;
      }
      ticks(yMax, yMin, st).forEach((v) => {
        const y = Y(v);
        g += `<line x1="${m.l}" x2="${W - m.r}" y1="${y}" y2="${y}" class="axis"/><text x="${m.l - 6}" y="${y + 4}" text-anchor="end" class="tick">${esc(fmt(v))}</text>`;
      });
      const every = small && xs.length > 6 ? 2 : 1;
      xs.forEach((v, i) => { if (i % every === 0 || i === xs.length - 1) g += `<text x="${X(v, i)}" y="${H - 8}" text-anchor="middle" class="tick">${esc(small && num ? "'" + String(v).slice(2) : v)}</text>`; });
      const ends = [];
      o.series.forEach((d) => {
        let path = "", pen = false, last = null;
        d.values.forEach((v, i) => {
          if (v == null || !isFinite(v)) { pen = false; return; }
          path += (pen ? "L" : "M") + X(xs[i], i).toFixed(1) + "," + Y(v).toFixed(1); pen = true; last = [X(xs[i], i), Y(v), v];
        });
        g += `<path d="${path}" fill="none" style="stroke:${d.color}" stroke-width="${d.width || 2.5}" stroke-linejoin="round"${d.dash ? ' stroke-dasharray="6 5"' : ""}/>`;
        d.values.forEach((v, i) => { if (v != null && isFinite(v)) g += `<circle cx="${X(xs[i], i)}" cy="${Y(v)}" r="${d.dash ? 2.5 : 3.5}" style="fill:${d.color}"/>`; });
        if (last && o.ends !== false) ends.push({ y: last[1], x: last[0], t: small ? fmt(last[2]) : `${d.name} ${fmt(last[2])}`, c: d.color });
      });
      ends.sort((a, b) => a.y - b.y);
      for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 16) ends[i].y = ends[i - 1].y + 16;
      ends.forEach((e) => { g += `<text x="${e.x + 8}" y="${e.y + 4}" style="fill:${e.c};font-weight:700">${esc(e.t)}</text>`; });
      g += `<line id="hv" x1="0" x2="0" y1="${m.t}" y2="${H - m.b}" class="axis" style="display:none"/><rect x="${m.l}" y="0" width="${W - m.l - m.r}" height="${H}" fill="transparent" class="hit"/>`;
      el.innerHTML = `<svg role="img" aria-label="${esc(o.label || "line chart")}">${g}</svg>`;
      const hit = el.querySelector(".hit"), hv = el.querySelector("#hv");
      hit.addEventListener("pointermove", (e) => {
        const bx = el.getBoundingClientRect().left, px = e.clientX - bx;
        let best = 0; xs.forEach((v, i) => { if (Math.abs(X(v, i) - px) < Math.abs(X(xs[best], best) - px)) best = i; });
        hv.setAttribute("x1", X(xs[best], best)); hv.setAttribute("x2", X(xs[best], best)); hv.style.display = "";
        showTip(e, `<b>${esc(xs[best])}</b><br>` + o.series.map((d) => `${esc(d.name)}: ${esc(d.values[best] == null ? "–" : fmt(d.values[best]))}`).join("<br>"));
      });
      hit.addEventListener("pointerleave", () => { hv.style.display = "none"; hideTip(); });
    });
  }

  // Stacked columns. o = {x, stacks:[{name,color,values}], fmt}
  function columns(el, o) {
    mount(el, () => {
      const s = svgOpen(el); if (!s) return;
      const { W, H, small } = s, m = { l: 46, r: 10, t: 12, b: 30 }, n = o.x.length;
      const tot = o.x.map((_, i) => o.stacks.reduce((t, d) => t + (d.values[i] || 0), 0));
      const yMax = niceMax(Math.max(...tot) * 1.08), fmt = o.fmt || ((v) => P(v, 0));
      const bw = Math.max(6, ((W - m.l - m.r) / n) * 0.62), X = (i) => m.l + ((i + 0.5) * (W - m.l - m.r)) / n;
      const Y = (v) => m.t + (1 - v / yMax) * (H - m.t - m.b);
      let g = "";
      ticks(yMax).forEach((v) => { g += `<line x1="${m.l}" x2="${W - m.r}" y1="${Y(v)}" y2="${Y(v)}" class="axis"/><text x="${m.l - 6}" y="${Y(v) + 4}" text-anchor="end" class="tick">${esc(fmt(v))}</text>`; });
      o.x.forEach((xv, i) => {
        let base = 0;
        o.stacks.forEach((d, j) => {
          const v = d.values[i] || 0, y1 = Y(base + v), y0 = Y(base);
          g += `<rect data-i="${i}" x="${X(i) - bw / 2}" y="${y1}" width="${bw}" height="${Math.max(0, y0 - y1)}" style="fill:${d.color}"/>`;
          base += v;
        });
        const lbl = typeof xv === "number" && small ? "'" + String(xv).slice(2) : String(xv);
        if (!small || i % 2 === 0 || i === n - 1) g += `<text x="${X(i)}" y="${H - 8}" text-anchor="middle" class="tick">${esc(lbl)}</text>`;
      });
      el.innerHTML = `<svg role="img" aria-label="${esc(o.label || "column chart")}">${g}</svg>`;
      el.querySelectorAll("rect[data-i]").forEach((r) => {
        r.addEventListener("pointermove", (e) => { const i = +r.dataset.i; showTip(e, `<b>${esc(o.x[i])}</b><br>` + o.stacks.map((d) => `${esc(d.name)}: ${esc(fmt(d.values[i] || 0))}`).join("<br>")); });
        r.addEventListener("pointerleave", hideTip);
      });
    });
  }

  // Scatter with least-squares line. o = {points:[{x,y,r,c,t}], fmtX, fmtY, xLab, yLab}
  function scatter(el, o) {
    mount(el, () => {
      const s = svgOpen(el); if (!s) return;
      const { W, H } = s, m = { l: 50, r: 16, t: 12, b: 44 }, pts = o.points;
      if (!pts.length) { el.innerHTML = '<p class="note">No districts with enough data for this year.</p>'; return; }
      const xMax = niceMax(Math.max(...pts.map((p) => p.x))), yMax = niceMax(Math.max(...pts.map((p) => p.y)));
      const X = (v) => m.l + (v / xMax) * (W - m.l - m.r), Y = (v) => m.t + (1 - v / yMax) * (H - m.t - m.b);
      let g = "";
      ticks(yMax).forEach((v) => { g += `<line x1="${m.l}" x2="${W - m.r}" y1="${Y(v)}" y2="${Y(v)}" class="axis"/><text x="${m.l - 6}" y="${Y(v) + 4}" text-anchor="end" class="tick">${esc(o.fmtY(v))}</text>`; });
      ticks(xMax).forEach((v) => { g += `<text x="${X(v)}" y="${H - 24}" text-anchor="middle" class="tick">${esc(o.fmtX(v))}</text>`; });
      g += `<text x="${(W + m.l) / 2}" y="${H - 4}" text-anchor="middle" class="tick">${esc(o.xLab)}</text>`;
      const fit = linreg(pts);
      if (fit) g += `<line x1="${X(0)}" y1="${Y(Math.max(0, fit.b))}" x2="${X(xMax)}" y2="${Y(Math.min(yMax, Math.max(0, fit.b + fit.a * xMax)))}" style="stroke:var(--ink)" stroke-dasharray="5 5" stroke-width="1.5"/>`;
      pts.forEach((p, i) => { g += `<circle data-i="${i}" cx="${X(p.x)}" cy="${Y(p.y)}" r="${p.r}" style="fill:${p.c};fill-opacity:.72;stroke:var(--bg)" stroke-width="1"/>`; });
      el.innerHTML = `<svg role="img" aria-label="scatter of districts">${g}</svg>`;
      el.querySelectorAll("circle").forEach((c) => {
        const p = pts[+c.dataset.i];
        c.addEventListener("pointermove", (e) => showTip(e, `<b>${esc(p.t)}</b><br>${esc(o.xLab)}: ${esc(o.fmtX(p.x))}<br>${esc(o.yLab)}: ${esc(o.fmtY(p.y))}`));
        c.addEventListener("pointerleave", hideTip);
        if (p.k) c.addEventListener("click", () => openDistrict(p.k));
      });
    });
  }
  function linreg(pts) {
    const n = pts.length; if (n < 3) return null;
    const mx = sum(pts, (p) => p.x) / n, my = sum(pts, (p) => p.y) / n;
    const sxx = sum(pts, (p) => (p.x - mx) ** 2), sxy = sum(pts, (p) => (p.x - mx) * (p.y - my)), syy = sum(pts, (p) => (p.y - my) ** 2);
    if (!sxx || !syy) return null;
    return { a: sxy / sxx, b: my - (sxy / sxx) * mx, r: sxy / Math.sqrt(sxx * syy) };
  }

  // HTML bar rows. rows = [{label, v, max, color, ci, val, k}]
  function barRows(el, rows, max) {
    const mx = max || Math.max(...rows.map((r) => (r.ci && r.ci[1]) || r.v || 0), 0.0001);
    el.innerHTML = rows.map((r, i) => `<div class="row"${r.k ? ` data-i="${i}" style="cursor:pointer"` : ""} title="${esc(r.title || "")}">
      <span class="lab">${esc(r.label)}</span>
      <span class="track"><span class="bar" style="width:${(100 * (r.v || 0)) / mx}%;background:${r.color || "var(--girls)"}"></span>${r.ci && r.ci[0] != null ? `<span class="ci" style="left:${(100 * r.ci[0]) / mx}%;width:${(100 * (r.ci[1] - r.ci[0])) / mx}%"></span>` : ""}</span>
      <span class="val">${esc(r.val ?? P(r.v))}</span></div>`).join("") || '<p class="note">No districts match.</p>';
    el.querySelectorAll("[data-i]").forEach((d) => d.addEventListener("click", () => openDistrict(rows[+d.dataset.i].k)));
  }

  // Heat table: rows x years, cell = {v, n}
  function heat(el, rowKeys, cols, cell, fmt, rowLabel) {
    el.innerHTML = `<table class="heat"><thead><tr><th>${esc(rowLabel)}</th>${cols.map((c) => `<th class="n">${esc(c)}</th>`).join("")}</tr></thead><tbody>` +
      rowKeys.map((r) => `<tr><td>${esc(r.label)}</td>${cols.map((c) => {
        const x = cell(r.key, c);
        if (!x || x.v == null) return '<td class="n" style="color:var(--muted)">·</td>';
        const a = Math.round(Math.min(1, x.v / (x.scale || 0.6)) * 70);
        return `<td class="n" title="${esc(N(x.n))} children" style="background:color-mix(in srgb,var(--girls) ${a}%,transparent);color:${a > 40 ? "#fff" : "inherit"}">${esc(fmt(x.v))}</td>`;
      }).join("")}</tr>`).join("") + "</tbody></table>";
  }

  function figs(el, items) {
    el.innerHTML = items.map((f) => `<div class="fig-n ${f.cls || ""}"><div class="v">${esc(f.v)}</div><div class="l">${esc(f.l)}</div>${f.d ? `<div class="d ${f.dc || ""}">${esc(f.d)}</div>` : ""}</div>`).join("");
  }

  // ---------------------------------------------------------------- data views
  const NAT = by(T("national"), (r) => r.scope);
  const natRow = (scope, y) => (NAT[scope] || []).find((r) => r.year === y);
  const PROV = T("provinces");
  const DY = T("district_year");
  const DYk = by(DY, (r) => r.k);
  const PRI = T("priority").map((p) => ({ ...p, name: dname(p.district_key), province: dprov(p.district_key) }));
  const PRIk = Object.fromEntries(PRI.map((p) => [p.district_key, p]));
  const COMP = (D.meta.comparable_regions || []).map((s) => s.toUpperCase());

  // ================================================================ 1 OVERVIEW
  let scope = "comparable";
  const scopeNote = {
    comparable: "Like-for-like: rural children in the five regions surveyed in every year.",
    rural: "Rural children, every region surveyed that year (AJK and Gilgit-Baltistan missing in 2025).",
    all: "Every child in the sample, rural and urban. The urban share changes by year, so trends mix populations.",
  };
  function overview() {
    const rows = YEARS.map((y) => natRow(scope, y));
    const a = rows[0], z = rows[rows.length - 1];
    const r0 = R(a.oosc, a.children), r1 = R(z.oosc, z.children);
    const g0 = R(a.girls_oosc, a.girls), g1 = R(z.girls_oosc, z.girls), b0 = R(a.boys_oosc, a.boys), b1 = R(z.boys_oosc, z.boys);
    $("ov-title").textContent = `Out-of-school rate ${r1 < r0 ? "fell" : "rose"} from ${P(r0, 0)} to ${P(r1, 0)} between ${FIRST} and ${LAST}`;
    $("ov-sub").textContent = `Girls ${P(g0, 0)} → ${P(g1, 0)}, boys ${P(b0, 0)} → ${P(b1, 0)}: the gender gap went from ${((g0 - b0) * 100).toFixed(0)} to ${((g1 - b1) * 100).toFixed(0)} points.`;
    const reliable = YEARS.filter((y) => !CAUTION_LEARN.includes(y)), ly = reliable[reliable.length - 1];
    const lr = natRow(scope, ly), lf = natRow(scope, reliable[0]);
    figs($("ov-figs"), [
      { v: P(r1), l: `out of school, ${LAST}`, d: `${PP((r1 - r0) * 100)} pts since ${FIRST}`, dc: r1 < r0 ? "down" : "up" },
      { v: P(g1), l: "girls", cls: "girls", d: `${PP((g1 - g0) * 100)} pts`, dc: g1 < g0 ? "down" : "up" },
      { v: P(b1), l: "boys", cls: "boys", d: `${PP((b1 - b0) * 100)} pts`, dc: b1 < b0 ? "down" : "up" },
      { v: P(R(lr.c5story, lr.c5n), 0), l: `class 5 can read a story, ${ly}`, d: `${PP((R(lr.c5story, lr.c5n) - R(lf.c5story, lf.c5n)) * 100)} pts since ${reliable[0]}` },
      { v: N(PRI.filter((p) => p.priority_tier === "Priority 1").length), l: "Priority 1 districts", d: "see Where to act" },
    ]);
    $("ov-scope-note").textContent = scopeNote[scope];
    lineChart($("ov-trend"), {
      x: YEARS, band: { from: 2019.4, to: 2021, label: "COVID-19" }, label: "out-of-school rate trend",
      series: [
        { name: "Girls", color: "var(--girls)", values: rows.map((r) => R(r.girls_oosc, r.girls)) },
        { name: "All", color: "var(--all)", values: rows.map((r) => R(r.oosc, r.children)), width: 3.5 },
        { name: "Boys", color: "var(--boys)", values: rows.map((r) => R(r.boys_oosc, r.boys)) },
      ],
    });
    columns($("ov-reason"), {
      x: YEARS, label: "never enrolled vs dropped out",
      stacks: [
        { name: "Never enrolled", color: "var(--girls)", values: rows.map((r) => R(r.never, r.children)) },
        { name: "Dropped out", color: "var(--warn)", values: rows.map((r) => R(r.dropped, r.children)) },
      ],
    });
    const provs = uniq(PROV.map((p) => p.province)).filter((p) => PROV.filter((r) => r.province === p).length >= 5);
    const pc = by(PROV, (r) => r.province + "|" + r.year);
    const lastRate = (p) => { const r = PROV.filter((x) => x.province === p).sort((a2, b2) => b2.year - a2.year)[0]; return R(r.oosc, r.children); };
    heat($("ov-prov"), provs.sort((a2, b2) => lastRate(b2) - lastRate(a2)).map((p) => ({ key: p, label: title(p) })), YEARS,
      (p, y) => { const r = (pc[p + "|" + y] || [])[0]; return r && r.children >= 200 ? { v: R(r.oosc, r.children), n: r.children } : null; }, (v) => (v * 100).toFixed(0), "Province");
    findings();
  }
  function findings() {
    const out = [];
    const cmp = (y) => natRow("comparable", y);
    const provRate = (p, y) => { const r = PROV.find((x) => x.province === p && x.year === y); return r && r.children >= 200 ? R(r.oosc, r.children) : null; };
    const provs = uniq(PROV.map((p) => p.province)).filter((p) => COMP.includes(p));
    const ch = provs.map((p) => ({ p, a: provRate(p, FIRST), z: provRate(p, LAST) })).filter((x) => x.a != null && x.z != null);
    if (ch.length) {
      const best = ch.sort((a, b) => (a.z - a.a) - (b.z - b.a))[0], worst = ch.slice().sort((a, b) => b.z - a.z)[0];
      out.push(`<b>${esc(title(best.p))}</b> improved most: ${P(best.a, 0)} → ${P(best.z, 0)} of rural children out of school (${FIRST}-${LAST}). <b>${esc(title(worst.p))}</b> remains highest at ${P(worst.z, 0)}.`);
    }
    if (YEARS.includes(2019) && YEARS.includes(2021)) {
      const a = cmp(2019), b = cmp(2021);
      out.push(`COVID-19: between 2019 and 2021 the rate rose ${P(R(a.oosc, a.children))} → ${P(R(b.oosc, b.children))}, driven by boys (${P(R(a.boys_oosc, a.boys))} → ${P(R(b.boys_oosc, b.boys))}); dropouts rose from ${P(R(a.dropped, a.oosc), 0)} to ${P(R(b.dropped, b.oosc), 0)} of out-of-school children.`);
    }
    const mom = T("factors").filter((f) => f.factor === "mother_went_to_school");
    const momYears = uniq(mom.map((f) => f.year)).filter((y) => mom.some((f) => f.year === y && f.level === "No") && mom.some((f) => f.year === y && f.level === "Yes"));
    if (momYears.length) {
      const y = Math.max(...momYears), no = mom.find((f) => f.year === y && f.level === "No"), yes = mom.find((f) => f.year === y && f.level === "Yes");
      out.push(`A mother's schooling is the strongest household link: in ${y}, ${P(R(no.o, no.n))} of children whose mother never went to school were out of school, against ${P(R(yes.o, yes.n))} when she did (${(R(no.o, no.n) / R(yes.o, yes.n)).toFixed(1)}×).`);
    }
    const lt = T("learning_type"), rel = YEARS.filter((y) => !CAUTION_LEARN.includes(y));
    const c5 = (y, t) => { const r = lt.filter((x) => x.year === y && x.type === t); return R(sum(r, (x) => x.c5s), sum(r, (x) => x.c5n)); };
    if (rel.length) {
      const y = rel[rel.length - 1];
      out.push(`Learning: in ${y} only ${P(c5(y, "Government"), 0)} of class-5 children in government schools and ${P(c5(y, "Private"), 0)} in private schools could read a class-2 story.`);
    }
    const teen = (y) => { const r = T("age").filter((x) => x.year === y && x.g === "F" && x.age >= 14); return R(sum(r, (x) => x.o), sum(r, (x) => x.n)); };
    out.push(`Adolescent girls (14-16) out of school: ${P(teen(FIRST), 0)} in ${FIRST}, ${P(teen(LAST), 0)} in ${LAST}.`);
    const top = PRI.filter((p) => p.priority_tier === "Priority 1");
    const topProv = Object.entries(by(top, (p) => p.province)).sort((a, b) => b[1].length - a[1].length);
    if (top.length) out.push(`${top.length} Priority 1 districts; ${topProv.map(([p, l]) => `${l.length} in ${esc(p)}`).join(", ")}. Highest: ${top.slice(0, 5).map((p) => esc(p.name)).join(", ")}.`);
    $("ov-findings").innerHTML = out.map((t) => `<li>${t}</li>`).join("");
  }
  $("ov-scope").addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    scope = b.dataset.v; $("ov-scope").querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", x === b)); overview();
  });

  // ================================================================ 2 WHERE TO ACT
  const W = { oosc_rate: [40, "var(--girls)", "out-of-school rate"], gender_gap_pp: [20, "#8a4fbf", "gender gap"], learning_poverty: [20, "var(--warn)", "learning poverty"], change_pp: [20, "var(--boys)", "lack of progress"] };
  let actSort = { k: "priority_rank", dir: 1 }, actAll = false;
  function act() {
    const provs = uniq(PRI.map((p) => p.province)).sort();
    if (!$("act-prov").options.length) {
      opts($("act-prov"), [["", "All provinces"], ...provs.map((p) => [p, p])], "");
      opts($("act-driver"), [["", "Any reason"], ...uniq(PRI.map((p) => p.main_driver)).map((d) => [d, d])], "");
    }
    const p1 = PRI.filter((p) => p.priority_tier === "Priority 1");
    const top = Object.entries(by(p1, (p) => p.province)).sort((a, b) => b[1].length - a[1].length)[0];
    $("act-title").textContent = top ? `${p1.length} districts need attention first; ${top[1].length} of them are in ${top[0]}` : "Where to act first";
    figs($("act-figs"), [
      { v: N(p1.length), l: "Priority 1 districts" },
      { v: P(R(sum(p1, (p) => p.oosc), sum(p1, (p) => p.children)), 0), l: "out of school in Priority 1 (pooled sample)", cls: "girls" },
      { v: P(R(sum(PRI, (p) => p.oosc), sum(PRI, (p) => p.children)), 0), l: "all ranked districts" },
      { v: N(PRI.filter((p) => p.data_check !== "OK").length), l: "districts to verify before acting" },
    ]);
    const f = { p: $("act-prov").value, t: $("act-tier").value, d: $("act-driver").value, q: $("act-q").value.trim().toLowerCase() };
    let rows = PRI.filter((r) => (!f.p || r.province === f.p) && (!f.t || r.priority_tier === f.t) && (!f.d || r.main_driver === f.d) && (!f.q || r.name.toLowerCase().includes(f.q)));
    rows.sort((a, b) => { const x = a[actSort.k], y = b[actSort.k]; return (x == null) - (y == null) || (x < y ? -1 : x > y ? 1 : 0) * actSort.dir; });
    const total = rows.length;
    if (!actAll) rows = rows.slice(0, 40);
    const th = (k, l, n) => `<th${n ? ' class="n"' : ""} data-sort="${k}">${l}${actSort.k === k ? (actSort.dir > 0 ? " ▲" : " ▼") : ""}</th>`;
    const tier = (t) => `<span class="tier ${t === "Priority 1" ? "t1" : t === "Priority 2" ? "t2" : "t3"}">${esc(t)}</span>`;
    $("act-table").innerHTML = `<thead><tr>${th("priority_rank", "#", 1)}${th("name", "District")}<th>Tier</th>${th("priority_score", "Score", 1)}<th class="hide-s">Why</th>${th("main_driver", "Main reason")}${th("oosc_rate", "Out of school", 1)}${th("gender_gap_pp", "Gap (pts)", 1)}${th("change_pp", "Change (pts)", 1)}${th("learning_poverty", "Cannot read (cl. 5)", 1)}<th>Surveys</th><th>Check</th></tr></thead><tbody>` +
      rows.map((r) => `<tr class="click" data-k="${esc(r.district_key)}"><td class="n">${r.priority_rank}</td><td><b>${esc(r.name)}</b><br><span class="note">${esc(r.province)}</span></td><td>${tier(r.priority_tier)}</td><td class="n">${r.priority_score.toFixed(1)}</td>
      <td class="hide-s"><div class="scorebar" title="score parts">${Object.entries(W).map(([k, [w, c]]) => `<i style="width:${(r["score_" + k] * w)}%;background:${c}"></i>`).join("")}</div></td>
      <td>${esc(r.main_driver)}</td><td class="n">${P(r.oosc_rate)}<br><span class="note">${P(r.oosc_rate_ci_low, 0)}–${P(r.oosc_rate_ci_high, 0)}</span></td><td class="n">${PP(r.gender_gap_pp)}</td>
      <td class="n ${r.change_pp > 0 ? "up" : "down"}">${r.change_pp == null ? "–" : PP(r.change_pp)}</td><td class="n">${P(r.learning_poverty, 0)}${r.learning_year ? `<br><span class="note">${r.learning_year}</span>` : ""}</td>
      <td class="n">${r.recent_from_year}${r.recent_from_year !== r.latest_year ? "-" + String(r.latest_year).slice(2) : ""}</td><td>${r.data_check === "OK" ? '<span class="ok">✓</span>' : `<span class="flag" title="${esc(r.data_check)}">⚠ verify</span>`}</td></tr>`).join("") + "</tbody>";
    $("act-count").innerHTML = `${rows.length} of ${total} matching districts shown (${PRI.length} ranked). Click a district for its profile. ` +
      (total > 40 ? `<button class="btn" id="act-more" type="button">${actAll ? "Show first 40" : `Show all ${total}`}</button>` : "");
    if ($("act-more")) $("act-more").addEventListener("click", () => { actAll = !actAll; act(); });
    $("act-table").querySelectorAll("th[data-sort]").forEach((h) => h.addEventListener("click", () => { const k = h.dataset.sort; actSort = { k, dir: actSort.k === k ? -actSort.dir : k === "priority_rank" || k === "name" ? 1 : -1 }; act(); }));
    $("act-table").querySelectorAll("tr[data-k]").forEach((tr) => tr.addEventListener("click", () => openDistrict(tr.dataset.k)));
  }
  ["act-prov", "act-tier", "act-driver"].forEach((id) => $(id).addEventListener("change", act));
  $("act-q").addEventListener("input", act);
  const csv = () => {
    const cols = ["priority_rank", "name", "province", "priority_tier", "priority_score", "main_driver", "data_check", "recent_from_year", "latest_year", "children", "oosc_rate", "oosc_rate_ci_low", "oosc_rate_ci_high", "gender_gap_pp", "change_pp", "learning_poverty", "learning_year"];
    return [cols.join(",")].concat(PRI.map((r) => cols.map((c) => { const v = r[c] ?? ""; return /[",\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : v; }).join(","))).join("\n");
  };
  $("act-csv").addEventListener("click", () => {
    try { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([csv()], { type: "text/csv" })); a.download = "district_priority_list.csv"; a.click(); }
    catch (e) { $("act-count").textContent = "Download is blocked here; use Copy table."; }
  });
  $("act-copy").addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(csv()); $("act-copy").textContent = "Copied"; setTimeout(() => ($("act-copy").textContent = "Copy table"), 1500); }
    catch (e) { $("act-count").textContent = "Copy was blocked by the browser."; }
  });

  // ================================================================ 3 DISTRICTS
  function districtStats(y) {
    return DY.filter((r) => r.year === y).map((r) => {
      const prev = (DYk[r.k] || []).filter((x) => x.year < y).sort((a, b) => b.year - a.year)[0];
      const rate = R(r.oosc, r.children);
      return { ...r, name: dname(r.k), province: dprov(r.k), rate, ci: wilson(rate, r.children), g: R(r.girls_oosc, r.girls), b: R(r.boys_oosc, r.boys),
        c5: r.c5n >= 20 ? R(r.c5story, r.c5n) : null, prev, prevRate: prev ? R(prev.oosc, prev.children) : null };
    });
  }
  function districts() {
    if (!$("dl-year").options.length) {
      opts($("dl-year"), YEARS.slice().reverse().map((y) => [y, y]), LAST);
      opts($("dl-prov"), [["", "All provinces"], ...uniq(Object.values(DIM).map((d) => d.province)).sort().map((p) => [p, p])], "");
    }
    const y = +$("dl-year").value, pv = $("dl-prov").value, min = +$("dl-min").value, show = $("dl-show").value;
    let rows = districtStats(y).filter((r) => r.children >= min && (!pv || r.province === pv));
    const ranked = rows.slice().sort((a, b) => b.rate - a.rate);
    const over40 = ranked.filter((r) => r.rate > 0.4).length;
    $("dl-title").textContent = ranked.length ? `${y}: ${over40} of ${ranked.length} districts have more than 40% of rural children out of school` : `${y}: no districts`;
    const pick = show === "top" ? ranked.slice(0, 25) : show === "bottom" ? ranked.slice(-25).reverse() : ranked;
    barRows($("dl-bars"), pick.map((r) => ({ label: r.name, v: r.rate, ci: r.ci, k: r.k, title: `${r.province}; ${N(r.children)} children; 95% range ${P(r.ci[0], 0)}–${P(r.ci[1], 0)}` })), Math.max(...pick.map((r) => r.ci[1] || 0)));
    const ch = rows.filter((r) => r.prev && r.prev.children >= 300 && r.children >= 300).map((r) => ({ ...r, d: r.rate - r.prevRate }));
    const sel = ch.slice().sort((a, b) => a.d - b.d).slice(0, 7).concat(ch.slice().sort((a, b) => b.d - a.d).slice(0, 7).reverse());
    $("dl-change-title").textContent = sel.length ? `Biggest changes since the previous survey (${sel[0].prev.year} → ${y})` : "Biggest changes since the previous survey";
    dumbbell($("dl-change"), sel);
    const pr = (k) => (PRIk[k] ? PRIk[k].priority_tier : "–");
    $("dl-table").innerHTML = `<thead><tr><th>District</th><th class="hide-s">Province</th><th class="n">Children</th><th class="n">Out of school</th><th class="n hide-s">95% range</th><th class="n">Girls</th><th class="n">Boys</th><th class="n">Gap</th><th class="n">Change</th><th class="n">Class 5 story</th><th>Priority</th></tr></thead><tbody>` +
      ranked.map((r) => `<tr class="click" data-k="${esc(r.k)}"><td>${esc(r.name)}</td><td class="hide-s">${esc(r.province)}</td><td class="n">${N(r.children)}</td><td class="n"><b>${P(r.rate)}</b></td><td class="n hide-s">${P(r.ci[0], 0)}–${P(r.ci[1], 0)}</td><td class="n">${P(r.g, 0)}</td><td class="n">${P(r.b, 0)}</td><td class="n">${r.g != null && r.b != null ? PP((r.g - r.b) * 100, 0) : "–"}</td><td class="n ${r.prevRate != null ? (r.rate > r.prevRate ? "up" : "down") : ""}">${r.prevRate != null ? PP((r.rate - r.prevRate) * 100, 0) : "–"}${r.prevRate != null && Math.abs(r.rate - r.prevRate) > 0.25 ? ' <span class="flag" title="moved more than 25 points since the previous survey - verify before acting">⚠</span>' : ""}</td><td class="n">${P(r.c5, 0)}</td><td>${esc(pr(r.k))}</td></tr>`).join("") + "</tbody>";
    $("dl-table").querySelectorAll("tr[data-k]").forEach((tr) => tr.addEventListener("click", () => openDistrict(tr.dataset.k)));
  }
  function dumbbell(el, rows) {
    mount(el, () => {
      const s = svgOpen(el); if (!s) return;
      if (!rows.length) { el.innerHTML = '<p class="note">No district has two surveys with 300+ children.</p>'; return; }
      const { W, H, small } = s, m = { l: small ? 96 : 130, r: 52, t: 8, b: 26 };
      const mx = niceMax(Math.max(...rows.flatMap((r) => [r.rate, r.prevRate])));
      const X = (v) => m.l + (v / mx) * (W - m.l - m.r), step = (H - m.t - m.b) / rows.length;
      let g = "";
      ticks(mx).forEach((v) => { g += `<line x1="${X(v)}" x2="${X(v)}" y1="${m.t}" y2="${H - m.b}" class="axis"/><text x="${X(v)}" y="${H - 6}" text-anchor="middle" class="tick">${esc(P(v, 0))}</text>`; });
      rows.forEach((r, i) => {
        const y = m.t + step * (i + 0.5), c = r.d < 0 ? "var(--good)" : "var(--bad)";
        g += `<text x="${m.l - 8}" y="${y + 4}" text-anchor="end">${esc(small ? r.name.slice(0, 12) : r.name)}</text>`;
        g += `<line x1="${X(r.prevRate)}" x2="${X(r.rate)}" y1="${y}" y2="${y}" style="stroke:${c}" stroke-width="3"/>`;
        g += `<circle cx="${X(r.prevRate)}" cy="${y}" r="4.5" style="fill:var(--muted)"/><circle cx="${X(r.rate)}" cy="${y}" r="5.5" style="fill:${c}"/>`;
        g += `<text x="${Math.max(X(r.rate), X(r.prevRate)) + 9}" y="${y + 4}" style="fill:${c};font-weight:700">${esc(PP(r.d * 100, 0) + (Math.abs(r.d) > 0.25 ? " ⚠" : ""))}</text>`;
      });
      el.innerHTML = `<svg role="img" aria-label="district changes">${g}</svg>`;
    });
  }
  ["dl-year", "dl-prov", "dl-show", "dl-min"].forEach((id) => $(id).addEventListener("change", districts));

  // ================================================================ 4 DISTRICT PROFILE
  let current = PRI.length ? PRI[0].district_key : Object.keys(DIM)[0];
  try { const s = localStorage.getItem("aser-district"); if (s && DIM[s]) current = s; } catch (e) { /* storage blocked */ }
  function openDistrict(k) { current = k; try { localStorage.setItem("aser-district", k); } catch (e) { /* ignore */ } if (location.hash === "#profile") profile(); else location.hash = "profile"; }
  function profile() {
    $("pf-list").innerHTML = Object.values(DIM).sort((a, b) => a.name.localeCompare(b.name)).map((d) => `<option value="${esc(d.name)}">${esc(d.province)}</option>`).join("");
    const k = current, d = DIM[k] || { name: dname(k), province: "" }, rows = (DYk[k] || []).slice().sort((a, b) => a.year - b.year);
    $("pf-q").value = d.name;
    if (!rows.length) { $("pf-title").textContent = `${d.name}: no rural survey data`; return; }
    const last = rows[rows.length - 1], first = rows[0], rate = R(last.oosc, last.children), ci = wilson(rate, last.children), p = PRIk[k];
    const g = R(last.girls_oosc, last.girls), b = R(last.boys_oosc, last.boys);
    const provRate = (y) => { const r = PROV.find((x) => x.province.toUpperCase() === String(d.province).toUpperCase() && x.year === y); return r ? R(r.oosc, r.children) : null; };
    $("pf-title").textContent = `${d.name}: ${P(rate, 0)} of rural children out of school in ${last.year}`;
    $("pf-sub").textContent = `${d.province}${d.parent && d.parent !== d.name ? `; split from ${d.parent}` : ""}. Surveyed in ${rows.length} of ${YEARS.length} years (${first.year}-${last.year}).`;
    const lrow = rows.filter((r) => !CAUTION_LEARN.includes(r.year) && r.c5n >= 20).pop();
    figs($("pf-figs"), [
      { v: P(rate), l: `out of school, ${last.year}`, d: `95% range ${P(ci[0], 0)}–${P(ci[1], 0)}` },
      { v: P(g, 0), l: "girls", cls: "girls", d: `boys ${P(b, 0)}` },
      { v: rows.length > 1 ? PP((rate - R(first.oosc, first.children)) * 100, 0) : "–", l: `points since ${first.year}`, dc: rate < R(first.oosc, first.children) ? "down" : "up", d: `province now ${P(provRate(last.year), 0)}` },
      { v: lrow ? P(R(lrow.c5story, lrow.c5n), 0) : "–", l: lrow ? `class 5 can read a story, ${lrow.year}` : "class 5 reading: too few tested" },
      { v: p ? "#" + p.priority_rank : "–", l: p ? `${p.priority_tier} of ${PRI.length}` : "not ranked (small sample)", d: p ? p.main_driver : "" },
    ]);
    const warn = [];
    if (p && p.data_check !== "OK") warn.push(p.data_check);
    if ((D.meta.dropout_caution_years || []).includes(last.year)) warn.push(`${last.year} records almost no dropouts, so rates for older children (11-16) are likely understated; compare with the previous survey.`);
    if (last.children < 300) warn.push(`Only ${N(last.children)} children sampled in ${last.year}: treat the rate as approximate.`);
    $("pf-check").innerHTML = warn.map((w) => `<div class="caution">${esc(w)}</div>`).join("");
    const ys = rows.map((r) => r.year);
    lineChart($("pf-trend"), { x: ys, series: [
      { name: d.name, color: "var(--girls)", values: rows.map((r) => R(r.oosc, r.children)), width: 3.5 },
      { name: d.province, color: "var(--boys)", values: ys.map(provRate) },
      { name: "Pakistan", color: "var(--muted)", values: ys.map((y) => { const r = natRow("rural", y); return R(r.oosc, r.children); }), dash: true },
    ] });
    lineChart($("pf-gender"), { x: ys, series: [
      { name: "Girls", color: "var(--girls)", values: rows.map((r) => (r.girls >= 30 ? R(r.girls_oosc, r.girls) : null)) },
      { name: "Boys", color: "var(--boys)", values: rows.map((r) => (r.boys >= 30 ? R(r.boys_oosc, r.boys) : null)) },
    ] });
    const det = T("district_detail").filter((x) => x.k === k && x.year === last.year);
    const bands = uniq(T("district_detail").map((x) => x.band)).sort((a, b) => parseInt(a) - parseInt(b));
    $("pf-age-title").textContent = `By age, ${last.year}`;
    barRows($("pf-age"), bands.flatMap((bd) => ["F", "M"].map((gg) => {
      const x = det.find((r) => r.band === bd && r.g === gg);
      return { label: `Age ${bd.split(" ")[0]}, ${gg === "F" ? "girls" : "boys"}`, v: x ? R(x.o, x.n) : null, color: gg === "F" ? "var(--girls)" : "var(--boys)", val: x ? `${P(R(x.o, x.n), 0)}` : "–", title: x ? `${N(x.n)} children` : "" };
    })), 1);
    const provRows = DY.filter((r) => r.year === last.year && dprov(r.k) === d.province);
    const sh = (rs, c) => R(sum(rs, (r) => r[c + "_yes"]), sum(rs, (r) => r[c + "_known"]));
    const ind = [["electricity", "Electricity"], ["toilet", "Toilet"], ["tv", "TV"], ["mother_went_to_school", "Mother went to school"], ["house_type", "Kacha (mud) house"]];
    $("pf-hh").innerHTML = `<thead><tr><th>Share of children with</th><th class="n">${esc(d.name)}</th><th class="n">${esc(d.province)}</th></tr></thead><tbody>` +
      ind.map(([c, l]) => { const a = sh([last], c), b2 = sh(provRows, c); return a == null && b2 == null ? `<tr><td>${l}</td><td class="n note" colspan="2">not collected in ${last.year}</td></tr>` : `<tr><td>${l}</td><td class="n">${P(a, 0)}</td><td class="n">${P(b2, 0)}</td></tr>`; }).join("") + "</tbody>";
    $("pf-years").innerHTML = `<thead><tr><th>Year</th><th class="n">Children</th><th class="n">Out of school</th><th class="n hide-s">95% range</th><th class="n">Girls</th><th class="n">Boys</th><th class="n">Never enrolled</th><th class="n">Dropped out</th><th class="n">Class 5 story</th></tr></thead><tbody>` +
      rows.slice().reverse().map((r) => { const rr = R(r.oosc, r.children), c = wilson(rr, r.children); return `<tr><td>${r.year}</td><td class="n">${N(r.children)}</td><td class="n"><b>${P(rr)}</b></td><td class="n hide-s">${P(c[0], 0)}–${P(c[1], 0)}</td><td class="n">${P(R(r.girls_oosc, r.girls), 0)}</td><td class="n">${P(R(r.boys_oosc, r.boys), 0)}</td><td class="n">${P(R(r.never, r.children), 0)}</td><td class="n">${P(R(r.dropped, r.children), 0)}</td><td class="n">${r.c5n >= 20 ? P(R(r.c5story, r.c5n), 0) : "–"}${CAUTION_LEARN.includes(r.year) && r.c5n >= 20 ? "*" : ""}</td></tr>`; }).join("") +
      `</tbody><caption class="note" style="caption-side:bottom;text-align:left">* learning not directly comparable in ${CAUTION_LEARN.join(" and ")}.</caption>`;
  }
  $("pf-q").addEventListener("change", () => {
    const v = $("pf-q").value.trim().toLowerCase(), hit = Object.values(DIM).find((d) => d.name.toLowerCase() === v) || Object.values(DIM).find((d) => d.name.toLowerCase().startsWith(v));
    if (hit) { current = hit.k; try { localStorage.setItem("aser-district", hit.k); } catch (e) { /* ignore */ } profile(); }
  });

  // ================================================================ 5 EQUITY
  function equity() {
    if (!$("eq-year").options.length) opts($("eq-year"), YEARS.filter((y) => y !== LAST).map((y) => [y, y]), FIRST);
    const cy = +$("eq-year").value, AGE = T("age"), ages = uniq(AGE.map((a) => a.age)).sort((a, b) => a - b);
    const ar = (y, g) => ages.map((a) => { const r = AGE.find((x) => x.year === y && x.g === g && x.age === a); return r ? R(r.o, r.n) : null; });
    const teen = (y, g) => { const r = AGE.filter((x) => x.year === y && x.g === g && x.age >= 14); return R(sum(r, (x) => x.o), sum(r, (x) => x.n)); };
    $("eq-title").textContent = `Girls aged 14-16: ${P(teen(cy, "F"), 0)} out of school in ${cy}, ${P(teen(LAST, "F"), 0)} in ${LAST}`;
    $("eq-age-title").textContent = `Out-of-school rate by age, ${cy} (dashed) and ${LAST}`;
    lineChart($("eq-age"), { x: ages, series: [
      { name: `Girls ${LAST}`, color: "var(--girls)", values: ar(LAST, "F") }, { name: `Boys ${LAST}`, color: "var(--boys)", values: ar(LAST, "M") },
      { name: `Girls ${cy}`, color: "var(--girls)", values: ar(cy, "F"), dash: true }, { name: `Boys ${cy}`, color: "var(--boys)", values: ar(cy, "M"), dash: true },
    ] });
    const provs = uniq(PROV.map((p) => p.province)).filter((p) => COMP.includes(p));
    const big = provs.filter((p) => PROV.filter((r) => r.province === p && r.girls >= 1000 && r.boys >= 1000).length >= 5);
    lineChart($("eq-gap"), { x: YEARS, fmt: (v) => v.toFixed(0), series: big.map((p, i) => ({ name: short(p), color: PAL[i % PAL.length], values: YEARS.map((y) => { const r = PROV.find((x) => x.province === p && x.year === y); return r && r.girls >= 1000 && r.boys >= 1000 ? (R(r.girls_oosc, r.girls) - R(r.boys_oosc, r.boys)) * 100 : null; }) })) });
    const rows = YEARS.map((y) => natRow("comparable", y));
    const dc = D.meta.dropout_caution_years || [];
    lineChart($("eq-drop"), { x: YEARS, band: { from: 2019.4, to: 2021, label: "COVID-19" }, series: [{ name: "Dropouts", color: "var(--warn)", values: rows.map((r, i) => (dc.includes(YEARS[i]) ? null : R(r.dropped, r.oosc))) }] });
    lineChart($("eq-teen"), { x: YEARS, series: [{ name: "Girls 14-16", color: "var(--girls)", values: YEARS.map((y) => teen(y, "F")) }, { name: "Boys 14-16", color: "var(--boys)", values: YEARS.map((y) => teen(y, "M")) }] });
  }
  $("eq-year").addEventListener("change", equity);

  // ================================================================ 6 DRIVERS
  const FL = { electricity: "Electricity at home", toilet: "Toilet at home", tv: "TV at home", house_owned: "House owned", house_type: "House type", mother_went_to_school: "Mother went to school", mother_education_band: "Mother's education" };
  const ORDER = ["No", "Yes", "None", "Primary (1-5)", "Middle (6-8)", "Matric (9-10)", "Higher (11+)", "Schooled, level unknown", "Kacha", "Semi-pacca", "Pacca", "Unknown"];
  const FAC = T("factors");
  function drivers() {
    if (!$("dr-factor").options.length) {
      opts($("dr-factor"), Object.entries(FL), "mother_education_band");
      opts($("dr-x"), [["mother_went_to_school", "% children whose mother went to school"], ["electricity", "% with electricity"], ["toilet", "% with a toilet"], ["tv", "% with a TV"], ["house_type", "% in a kacha (mud) house"], ["c5", "Class 5 story reading"]], "mother_went_to_school");
    }
    const f = $("dr-factor").value, rows = FAC.filter((r) => r.factor === f && r.level !== "Unknown");
    const ys = uniq(rows.map((r) => r.year)).filter((y) => rows.filter((r) => r.year === y).length > 1).sort((a, b) => b - a);
    const prevY = +$("dr-year").value;
    opts($("dr-year"), ys.map((y) => [y, y]), ys.includes(prevY) ? prevY : ys[0]);
    const y = +$("dr-year").value, lv = rows.filter((r) => r.year === y).sort((a, b) => ORDER.indexOf(a.level) - ORDER.indexOf(b.level));
    const hi = lv.slice().sort((a, b) => R(b.o, b.n) - R(a.o, a.n))[0], lo = lv.slice().sort((a, b) => R(a.o, a.n) - R(b.o, b.n))[0];
    $("dr-title").textContent = hi && lo ? `${FL[f]}: ${P(R(hi.o, hi.n), 0)} out of school for "${hi.level}" vs ${P(R(lo.o, lo.n), 0)} for "${lo.level}" (${y})` : "What goes with being out of school";
    $("dr-bars-title").textContent = `${FL[f]}, ${y}`;
    barRows($("dr-bars"), lv.flatMap((r) => [
      { label: `${r.level}`, v: R(r.o, r.n), color: "var(--all)", val: P(R(r.o, r.n), 0), title: `${N(r.n)} children` },
      { label: `${r.level}: girls`, v: R(r.go, r.gn), color: "var(--girls)", val: P(R(r.go, r.gn), 0), title: `${N(r.gn)} girls` },
    ]));
    const bin = ["mother_went_to_school", "electricity", "toilet", "tv", "house_owned"];
    $("dr-rr").innerHTML = `<thead><tr><th>Without…</th>${YEARS.map((yy) => `<th class="n">${yy}</th>`).join("")}</tr></thead><tbody>` + bin.map((b) => `<tr><td>${esc(FL[b])}</td>${YEARS.map((yy) => {
      const no = FAC.find((r) => r.factor === b && r.year === yy && r.level === "No"), yes = FAC.find((r) => r.factor === b && r.year === yy && r.level === "Yes");
      if (!no || !yes || no.n < 100 || yes.n < 100) return '<td class="n" style="color:var(--muted)">·</td>';
      const rr = R(no.o, no.n) / R(yes.o, yes.n), a = Math.round(Math.min(1, (rr - 1) / 2.5) * 60);
      return `<td class="n" style="background:color-mix(in srgb,var(--girls) ${a}%,transparent)">${rr.toFixed(1)}×</td>`;
    }).join("")}</tr>`).join("") + "</tbody>";
    // scatter across districts
    const xs = $("dr-x").value, sys = YEARS.filter((yy) => DY.some((r) => r.year === yy && (xs === "c5" ? r.c5n >= 20 : r[xs + "_known"] > 0))).reverse();
    const sp = +$("dr-sy").value;
    opts($("dr-sy"), sys.map((yy) => [yy, yy]), sys.includes(sp) ? sp : sys[0]);
    const sy = +$("dr-sy").value, provs = uniq(DY.map((r) => dprov(r.k))).sort(), pcol = Object.fromEntries(provs.map((p, i) => [p, PAL[i % PAL.length]]));
    const pts = DY.filter((r) => r.year === sy && r.children >= 300).map((r) => {
      const x = xs === "c5" ? (r.c5n >= 30 ? R(r.c5story, r.c5n) : null) : r[xs + "_known"] >= 100 ? R(r[xs + "_yes"], r[xs + "_known"]) : null;
      return x == null ? null : { x, y: R(r.oosc, r.children), r: 3 + Math.sqrt(r.children) / 12, c: pcol[dprov(r.k)], t: `${dname(r.k)} (${dprov(r.k)})`, k: r.k };
    }).filter(Boolean);
    const xl = $("dr-x").selectedOptions[0].textContent;
    scatter($("dr-scatter"), { points: pts, fmtX: (v) => P(v, 0), fmtY: (v) => P(v, 0), xLab: xl, yLab: "out of school" });
    const fit = linreg(pts);
    $("dr-r").textContent = fit ? `Correlation r = ${fit.r.toFixed(2)} across ${pts.length} districts (${sy})` : "Not enough districts";
    $("dr-r-text").textContent = fit ? `${Math.abs(fit.r) >= 0.5 ? "Strong" : Math.abs(fit.r) >= 0.3 ? "Moderate" : "Weak"} ${fit.r < 0 ? "negative" : "positive"} link: districts with a higher "${xl}" tend to have ${fit.r < 0 ? "fewer" : "more"} children out of school. Each dot is a district (size = children sampled); click one for its profile.` : "";
    $("dr-legend").innerHTML = provs.filter((p) => pts.some((q) => q.t.endsWith(`(${p})`))).map((p) => `<span><i style="background:${pcol[p]}"></i>${esc(p)}</span>`).join("");
  }
  ["dr-factor", "dr-year", "dr-x", "dr-sy"].forEach((id) => $(id).addEventListener("change", drivers));

  // ================================================================ 7 LEARNING
  function learning() {
    const LT = T("learning_type"), LC = T("learning_class");
    const c5 = (y, f) => { const r = LT.filter((x) => x.year === y && f(x)); return R(sum(r, (x) => x.c5s), sum(r, (x) => x.c5n)); };
    const rel = YEARS.filter((y) => !CAUTION_LEARN.includes(y)), ly = rel[rel.length - 1];
    const gov = c5(ly, (x) => x.type === "Government"), pvt = c5(ly, (x) => x.type === "Private"), all = c5(ly, () => true);
    $("ln-title").textContent = `In ${ly}, ${P(1 - all, 0)} of class-5 children could not read a class-2 story`;
    const div = (y) => { const r = natRow("comparable", y); return R(r.c5div, r.c5dn); };
    const oos = (y) => { const r = LT.filter((x) => x.year === y && x.type === "Not enrolled"); return R(sum(r, (x) => x.s), sum(r, (x) => x.sn)); };
    figs($("ln-figs"), [
      { v: P(all, 0), l: `class 5 can read a story, ${ly}`, d: `${PP((all - c5(FIRST, () => true)) * 100)} pts since ${FIRST}` },
      { v: P(div(ly), 0), l: `class 5 can do division, ${ly}` },
      { v: PP((pvt - gov) * 100, 0), l: `private vs government (pts), ${ly}`, d: `${FIRST}: ${PP((c5(FIRST, (x) => x.type === "Private") - c5(FIRST, (x) => x.type === "Government")) * 100, 0)}` },
      { v: P(oos(ly), 0), l: `out-of-school children who can read a story, ${ly}`, cls: "girls" },
    ]);
    $("ln-caution").textContent = `${CAUTION_LEARN.join(" and ")} learning results are not directly comparable with earlier years (testing differences; see Data quality). They are shown, shaded.`;
    const band = CAUTION_LEARN.length ? { from: Math.min(...CAUTION_LEARN) - 0.6, to: Math.max(...CAUTION_LEARN), label: "caution" } : null;
    lineChart($("ln-type"), { x: YEARS, band, series: [
      { name: "Private", color: "var(--boys)", values: YEARS.map((y) => c5(y, (x) => x.type === "Private")) },
      { name: "All", color: "var(--all)", values: YEARS.map((y) => c5(y, () => true)), width: 3.5 },
      { name: "Government", color: "var(--girls)", values: YEARS.map((y) => c5(y, (x) => x.type === "Government")) },
    ] });
    if (!$("ln-year").options.length) opts($("ln-year"), YEARS.slice().reverse().map((y) => [y, y]), ly);
    const yy = +$("ln-year").value, cls = ["Pre-primary", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10"];
    const cr = cls.map((c) => LC.find((x) => x.year === yy && x.cls === c));
    $("ln-class-title").textContent = `Reading and maths by class, ${yy}`;
    lineChart($("ln-class"), { x: cls.map((c) => (c === "Pre-primary" ? "Pre" : c)), series: [
      { name: "Story", color: "var(--girls)", values: cr.map((r) => (r && r.n >= 50 ? R(r.s, r.n) : null)) },
      { name: "Division", color: "var(--boys)", values: cr.map((r) => (r && r.dn >= 50 ? R(r.dv, r.dn) : null)) },
    ], yMax: 1 });
    const provs = uniq(PROV.map((p) => p.province)).filter((p) => PROV.filter((r) => r.province === p && r.c5n >= 50).length >= 4);
    heat($("ln-prov"), provs.map((p) => ({ key: p, label: title(p) })), YEARS, (p, y) => { const r = PROV.find((x) => x.province === p && x.year === y); return r && r.c5n >= 50 ? { v: R(r.c5story, r.c5n), n: r.c5n, scale: 1 } : null; }, (v) => (v * 100).toFixed(0) + (CAUTION_LEARN.length ? "" : ""), "Province");
    const gr = (g) => YEARS.map((y) => { const r = LT.filter((x) => x.year === y && x.g === g); return R(sum(r, (x) => x.s), sum(r, (x) => x.sn)); });
    lineChart($("ln-gender"), { x: YEARS, band, series: [{ name: "Girls", color: "var(--girls)", values: gr("F") }, { name: "Boys", color: "var(--boys)", values: gr("M") }] });
  }
  $("ln-year").addEventListener("change", learning);

  // ================================================================ 8 LIVE
  function live() {
    const day = T("live_day"), rej = T("live_rejections"), bat = T("live_batches");
    if (!day.length) { $("lv-empty").textContent = "No live data yet: run steps 2.9-2.10 (event generator and stream), then 7 and 11."; return; }
    const inp = sum(bat, (b) => b.input_rows), ok = sum(bat, (b) => b.valid_rows), bad = sum(bat, (b) => b.rejected_rows), rec = bat.filter((b) => b.reconciled === true || b.reconciled === 1).length;
    figs($("lv-figs"), [
      { v: N(sum(day, (r) => r.children)), l: "children 5-16 reported" },
      { v: P(R(sum(day, (r) => r.oosc), sum(day, (r) => r.children))), l: "out of school (provisional)", cls: "girls" },
      { v: P(R(bad, inp)), l: `events quarantined (${N(bad)} of ${N(inp)})` },
      { v: `${rec}/${bat.length}`, l: "batches reconciled", d: rec === bat.length ? "received = accepted + quarantined" : "MISMATCH - check stream log", dc: rec === bat.length ? "down" : "up" },
      { v: N(uniq(day.map((r) => r.district_key)).length), l: "districts reporting" },
    ]);
    const dates = uniq(day.map((r) => r.event_date)).sort();
    columns($("lv-day"), { x: dates, fmt: (v) => N(Math.round(v)), stacks: [
      { name: "In school", color: "var(--boys)", values: dates.map((d) => sum(day.filter((r) => r.event_date === d), (r) => r.children - r.oosc)) },
      { name: "Out of school", color: "var(--girls)", values: dates.map((d) => sum(day.filter((r) => r.event_date === d), (r) => r.oosc)) }] });
    barRows($("lv-rej"), rej.slice().sort((a, b) => b.rows - a.rows).map((r) => ({ label: r.reject_reason.replace(/_/g, " "), v: r.rows, color: "var(--warn)", val: N(r.rows) })));
    $("lv-batches").innerHTML = `<thead><tr><th class="n">Batch</th><th>Processed</th><th class="n">Received</th><th class="n">Accepted</th><th class="n">Quarantined</th><th>Reconciled</th></tr></thead><tbody>` +
      bat.map((b) => `<tr><td class="n">${esc(b.batch_id)}</td><td>${esc(String(b.processed_at).replace("T", " ").slice(0, 16))}</td><td class="n">${N(b.input_rows)}</td><td class="n">${N(b.valid_rows)}</td><td class="n">${N(b.rejected_rows)}</td><td>${b.reconciled === true || b.reconciled === 1 ? '<span class="ok">✓</span>' : '<span class="fail">✗</span>'}</td></tr>`).join("") + "</tbody>";
    const dd = Object.entries(by(day, (r) => r.district_key)).map(([k, rs]) => ({ k, n: sum(rs, (r) => r.children), o: sum(rs, (r) => r.oosc), s: Math.max(...rs.map((r) => r.active_surveyors)) })).sort((a, b) => b.n - a.n).slice(0, 25);
    $("lv-dist").innerHTML = `<thead><tr><th>District</th><th class="n">Children</th><th class="n">Out of school</th><th class="n">Surveyors</th></tr></thead><tbody>` + dd.map((r) => `<tr><td>${esc(dname(r.k))}</td><td class="n">${N(r.n)}</td><td class="n">${P(R(r.o, r.n), 0)}</td><td class="n">${N(r.s)}</td></tr>`).join("") + "</tbody>";
  }

  // ================================================================ 9 QUALITY
  function quality() {
    const G = T("gates"), rej = T("rejections"), cov = T("coverage");
    const passed = G.filter((g) => g.passed === true || g.passed === 1).length;
    $("dq-title").textContent = G.length ? (passed === G.length ? `All ${G.length} quality gates passed across ${uniq(G.map((g) => g.year)).length} survey years` : `${G.length - passed} quality gates FAILED`) : "Can these numbers be trusted?";
    const scope = ["age_out_of_scope", "age_missing_or_invalid", "area_out_of_scope"];
    figs($("dq-figs"), [
      { v: `${passed}/${G.length}`, l: "gates passed (latest run)" },
      { v: N(sum(cov, (c) => c.children)), l: "children analysed (5-16)" },
      { v: N(sum(rej, (r) => r.rows)), l: "records set aside, kept in quarantine" },
      { v: N(sum(rej.filter((r) => !scope.includes(r.reason)), (r) => r.rows)), l: "set aside for data errors (rest: outside ages 5-16)" },
    ]);
    const gates = uniq(G.map((g) => g.gate)).sort(), gy = uniq(G.map((g) => g.year)).sort();
    $("dq-gates").innerHTML = `<thead><tr><th>Year</th>${gates.map((g) => `<th class="n" title="${esc(g)}">${esc(g.split(" ")[0])}</th>`).join("")}</tr></thead><tbody>` + gy.map((y) => `<tr><td>${y}</td>${gates.map((g) => {
      const x = G.find((r) => r.year === y && r.gate === g); if (!x) return "<td></td>";
      const ok = x.passed === true || x.passed === 1;
      return `<td class="n"><button class="btn" style="min-height:32px;padding:2px 8px" data-d="${esc(y + " · " + g + ": " + x.detail)}" aria-label="${esc(g)} ${y}"><span class="${ok ? "ok" : "fail"}">${ok ? "✓" : "✗"}</span></button></td>`;
    }).join("")}</tr>`).join("") + "</tbody>";
    $("dq-gates").querySelectorAll("button[data-d]").forEach((b) => b.addEventListener("click", () => { $("dq-gate-detail").textContent = b.dataset.d; }));
    const reasons = uniq(rej.map((r) => r.reason)), cols = ["var(--muted)", "var(--warn)", "var(--girls)", "var(--boys)", "#8a4fbf"];
    $("dq-rej-legend").innerHTML = reasons.map((rs, i) => `<span><i style="background:${cols[i % cols.length]}"></i>${esc(rs.replace(/_/g, " "))}</span>`).join("");
    columns($("dq-rej"), { x: gy, fmt: (v) => N(Math.round(v)), stacks: reasons.map((rs, i) => ({ name: rs.replace(/_/g, " "), color: cols[i % cols.length], values: gy.map((y) => sum(rej.filter((r) => r.year === y && r.reason === rs), (r) => r.rows)) })) });
    $("dq-cov").innerHTML = `<thead><tr><th>Year</th><th class="n">Districts</th><th class="n">Children 5-16</th><th class="n">Rural</th><th class="n">Urban</th><th class="n">Regions</th><th>Gates</th></tr></thead><tbody>` + cov.map((c) => {
      const g = G.filter((x) => x.year === c.year), ok = g.length && g.every((x) => x.passed === true || x.passed === 1);
      return `<tr><td>${c.year}</td><td class="n">${N(c.districts)}</td><td class="n">${N(c.children)}</td><td class="n">${N(c.rural)}</td><td class="n">${N(c.urban)}</td><td class="n">${N(c.provinces)}</td><td>${g.length ? (ok ? '<span class="ok">all passed</span>' : '<span class="fail">failed</span>') : "–"}</td></tr>`;
    }).join("") + "</tbody>";
  }

  // ================================================================ routing
  const PAGES = { overview, act, districts, profile, equity, drivers, learning, live, quality };
  const done = {};
  function route() {
    let p = (location.hash || "#overview").slice(1);
    if (!PAGES[p]) p = "overview";
    document.querySelectorAll("section.page").forEach((s) => s.classList.toggle("on", s.id === "p-" + p));
    document.querySelectorAll("#nav a").forEach((a) => a.classList.toggle("on", a.getAttribute("href") === "#" + p));
    if (!done[p] || p === "profile") { PAGES[p](); done[p] = true; }
    hideTip();
    window.scrollTo(0, 0);
  }
  window.addEventListener("hashchange", route);
  $("src").textContent = `ASER Pakistan ${FIRST}-${LAST} · ${YEARS.length} surveys · data of ${String(D.meta.generated_at).slice(0, 10)}`;
  $("foot").textContent = `Source: ${D.meta.source}. Children aged 5-16. Built by the ASER pipeline (steps 1-11); figures are sample proportions, not population counts.`;
  route();
})();
