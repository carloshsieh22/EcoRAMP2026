// Page wiring: builds controls from the payload (P), calls Core on every change,
// and draws the map, KPI tiles, charts and table. No data rules live here.
(() => {
  const PP = P.plants, L = P.lines;
  const $ = id => document.getElementById(id);
  const {fmt, power} = Core;
  const STATUS_KEYS = PP.statuses.map(s => s.label);
  const PLOT_CFG = {displayModeBar: false, responsive: true};
  const FONT = {family: "system-ui, -apple-system, 'Segoe UI', sans-serif", size: 12, color: "#55554f"};

  // ---- controls ---------------------------------------------------------------
  function checkbox(container, value, labelHtml, checked, title) {
    const l = document.createElement("label");
    if (title) l.title = title;
    const cb = document.createElement("input");
    cb.type = "checkbox"; cb.value = value; cb.checked = checked; cb.dataset.def = checked ? "1" : "";
    cb.addEventListener("change", schedule);
    l.appendChild(cb);
    const span = document.createElement("span"); span.innerHTML = labelHtml;
    l.appendChild(span);
    $(container).appendChild(l);
    return cb;
  }
  const layerBoxes = [checkbox("layers", "plants", "Power plants", true)]
    .concat(L ? [checkbox("layers", "lines", "Transmission lines", true)] : []);
  const statusBoxes = PP.statuses.map((s, k) => checkbox("statuses", k, s.label, s.on));
  const techBoxes = PP.groups.map((g, k) => checkbox("techs", k,
    `<i class="sw" style="background:${PP.colors[k]}"></i>${g}`, true,
    `${g} (${PP.tiers[k]}):\n` + PP.techs[k].join("\n")));
  const voltBoxes = L ? L.data.map(c => checkbox("volts", c.name,
    `<i class="swl" style="height:${Math.max(2, c.width * 1.6)}px;background:${c.color}"></i>${c.name}`,
    L.on.includes(c.name))) : [];
  if (!L) $("voltSection").hidden = true;

  PP.states.forEach((s, i) => $("state").add(new Option(`${PP.stateNames[i]} (${s})`, i)));
  PP.nercs.forEach((n, i) => $("nerc").add(new Option(n === PP.nercNames[i] ? n : `${n} – ${PP.nercNames[i]}`, i)));
  $("state").addEventListener("change", () => { refocus = true; schedule(); });
  $("nerc").addEventListener("change", () => { refocus = true; schedule(); });

  const lo = $("lo"), hi = $("hi");
  [lo, hi].forEach(el => { el.min = P.logMin; el.max = P.logMax; });
  lo.value = P.logMin; hi.value = P.logMax;
  lo.addEventListener("input", () => { if (+lo.value > +hi.value) hi.value = lo.value; schedule(); });
  hi.addEventListener("input", () => { if (+hi.value < +lo.value) lo.value = hi.value; schedule(); });

  $("allTech").onclick = () => { techBoxes.forEach(b => b.checked = true); schedule(); };
  $("noTech").onclick = () => { techBoxes.forEach(b => b.checked = false); schedule(); };
  $("reset").onclick = () => {
    [...layerBoxes, ...statusBoxes, ...techBoxes, ...voltBoxes].forEach(b => b.checked = !!b.dataset.def);
    $("state").value = "-1"; $("nerc").value = "-1";
    lo.value = P.logMin; hi.value = P.logMax;
    closeCard(); refocus = true; schedule();
  };

  function filters() {
    const [cLo, cHi] = Core.capBounds(+lo.value, +hi.value, P.logMin);
    return {
      layers: new Set(layerBoxes.filter(b => b.checked).map(b => b.value)),
      statuses: statusBoxes.map(b => b.checked),
      groups: new Set(techBoxes.filter(b => b.checked).map(b => +b.value)),
      classes: new Set(voltBoxes.filter(b => b.checked).map(b => b.value)),
      lo: cLo, hi: cHi, state: +$("state").value, nerc: +$("nerc").value,
    };
  }

  // ---- map ----------------------------------------------------------------------
  let view = {center: {lat: 39, lon: -97}, zoom: 3.3}, viewRev = 0, refocus = false, highlight = null;

  // Transmission lines and state borders live in the map engine (MapLibre) itself, added
  // once as GeoJSON sources. Filters only flip visibility / filters on those layers, so
  // plant filters never touch the ~350k line vertices. Plotly draws the plant dots.
  // Layer order (bottom -> top): basemap, state outlines, lines, mask outside the
  // selected state, selected-state outline, plant dots.
  const LG = L ? Core.linesGeoJSON(L) : null;
  const lineClasses = LG ? LG.classes : [];
  const SG = P.states;   // GeoJSON FeatureCollection, properties.s = state code
  const stateBounds = SG ? new Map(SG.features.map(ft => [ft.properties.s, Core.geoBounds(ft.geometry)])) : new Map();
  let geoMap = null, lineVis = [], selState = null, lastF = null, plantHover = false;
  const tip = $("lineTip");

  function mapMessage(text) { $("mapMsg").textContent = text; $("mapMsg").hidden = !text; }
  // The map engine (MapLibre 6) can't load map data on file:// pages: the map stays blank
  if (location.protocol === "file:")
    mapMessage("The map can't draw when this file is opened directly. Run `python src/infra_map.py` "
             + "(or the notebook's last cell) and use the http://127.0.0.1 link it opens.");

  const OUR_LAYERS = ["st-line", ...lineClasses.map((_, k) => "tx-" + k), "st-mask", "st-sel"];

  function attachLayers() {
    const m = $("map")._fullLayout && $("map")._fullLayout.map && $("map")._fullLayout.map._subplot
      && $("map")._fullLayout.map._subplot.map;
    if (!m) return setTimeout(attachLayers, 200);
    if (!m.__ecoBound) {   // bind once, even if adding the layers needs retries
      m.__ecoBound = true;
      m.on("error", e => {   // usually the background tiles (offline / blocked network)
        if (e && e.error && /fetch|load|NetworkError|status/i.test(String(e.error.message || e.error)))
          mapMessage("Background map tiles could not load (offline or blocked network). Plants and lines still draw.");
      });
      m.getCanvas().addEventListener("webglcontextlost", () =>
        mapMessage("The browser ran out of graphics memory and stopped drawing the map. Reload the page."));
    }
    if (!LG && !SG) return;
    if (!m.getStyle()) return setTimeout(attachLayers, 200);   // basemap style still loading
    try {
      const firstPlotly = m.getStyle().layers.find(l => l.id.startsWith("plotly-"));
      const below = firstPlotly && firstPlotly.id;   // everything we add sits beneath the plant dots
      if (SG) {
        m.addSource("states", {type: "geojson", data: SG});
        m.addLayer({id: "st-line", type: "line", source: "states",
          paint: {"line-color": "#8a8984", "line-opacity": 0.8,
                  "line-width": ["interpolate", ["linear"], ["zoom"], 3, 0.6, 7, 1.4]}}, below);
      }
      if (LG) {
        m.addSource("tx", {type: "geojson", data: LG.fc, tolerance: 0.5});
        lineClasses.forEach((c, k) => m.addLayer({   // low -> high voltage, so the backbone draws on top
          id: "tx-" + k, type: "line", source: "tx", filter: ["==", ["get", "c"], k],
          layout: {visibility: "none", "line-join": "round", "line-cap": "round"},
          paint: {"line-color": c.color, "line-width": c.width, "line-opacity": 0.9},
        }, below));
      }
      if (SG) {
        // Fade everything outside the selected state (basemap and lines), then outline it
        m.addSource("mask", {type: "geojson", data: Core.maskOutside(null)});
        m.addLayer({id: "st-mask", type: "fill", source: "mask", layout: {visibility: "none"},
          paint: {"fill-color": "#f7f7f5", "fill-opacity": 0.72}}, below);
        m.addLayer({id: "st-sel", type: "line", source: "states", layout: {visibility: "none", "line-join": "round"},
          paint: {"line-color": "#1f1f1d", "line-width": ["interpolate", ["linear"], ["zoom"], 3, 1.6, 7, 3]}}, below);
      }
    } catch (err) {   // style not ready yet: undo any partial add and retry shortly
      if (!/style is not done loading/i.test(err.message)) console.warn("map layers: retrying after " + err.message);
      OUR_LAYERS.forEach(id => { if (m.getLayer(id)) m.removeLayer(id); });
      ["tx", "states", "mask"].forEach(id => { if (m.getSource(id)) m.removeSource(id); });
      return setTimeout(attachLayers, 200);
    }
    geoMap = m; lineVis = lineClasses.map(() => false); selState = null;
    if (lastF) syncLayers(lastF);

    // Line hover: a small tooltip, unless Plotly is already showing a plant's hover
    m.on("mousemove", e => {
      const ids = lineClasses.map((_, k) => "tx-" + k).filter((_, k) => lineVis[k]);
      const hit = !plantHover && ids.length && m.queryRenderedFeatures(
        [[e.point.x - 4, e.point.y - 4], [e.point.x + 4, e.point.y + 4]], {layers: ids});
      if (!hit || !hit.length) { tip.hidden = true; return; }
      const top = hit.reduce((a, b) => (b.properties.c > a.properties.c ? b : a));   // highest voltage wins
      tip.innerHTML = Core.lineHover(L, top.properties.c, top.properties.i);
      tip.style.left = Math.max(4, Math.min(e.point.x + 14, $("map").clientWidth - 300)) + "px";
      tip.style.top = (e.point.y + 14) + "px";
      tip.hidden = false;
    });
    ["mouseout", "movestart"].forEach(ev => m.on(ev, () => { tip.hidden = true; }));
  }

  function syncLayers(f) {
    lastF = f;
    if (!geoMap) return;
    lineClasses.forEach((c, k) => {
      const on = f.layers.has("lines") && f.classes.has(c.name);
      if (on !== lineVis[k]) { geoMap.setLayoutProperty("tx-" + k, "visibility", on ? "visible" : "none"); lineVis[k] = on; }
    });
    if (!f.layers.has("lines")) tip.hidden = true;
    const code = f.state >= 0 ? PP.states[f.state] : null;
    if (SG && code !== selState) {
      selState = code;
      geoMap.setLayoutProperty("st-mask", "visibility", code ? "visible" : "none");
      geoMap.setLayoutProperty("st-sel", "visibility", code ? "visible" : "none");
      if (code) {
        const ft = SG.features.find(x => x.properties.s === code);
        geoMap.getSource("mask").setData(Core.maskOutside(ft && ft.geometry));
        geoMap.setFilter("st-sel", ["==", ["get", "s"], code]);
      }
    }
  }

  function drawMap(f, res) {
    const traces = [];
    const plantsOn = f.layers.has("plants");
    res.points.forEach((p, g) => traces.push({
      type: "scattermap", mode: "markers", name: PP.groups[g], visible: plantsOn && p.lat.length > 0,
      lat: p.lat, lon: p.lon, hovertext: p.text, hoverinfo: "text", customdata: p.row,
      marker: {size: 7, color: PP.colors[g], opacity: p.opacity},
    }));
    if (highlight) traces.push({   // halo on the selected plant (scattermap has no hollow markers)
      type: "scattermap", mode: "markers", lat: [highlight.lat], lon: [highlight.lon], hoverinfo: "skip",
      marker: {size: 22, color: "#1f1f1d", opacity: 0.25}, showlegend: false,
    });
    if (refocus) {
      const m = $("map");
      const box = (f.state >= 0 && stateBounds.get(PP.states[f.state]))
        || ((f.state >= 0 || f.nerc >= 0) && res.bounds);
      view = box
        ? Core.fitView(box, m.clientWidth, m.clientHeight)
        : {center: {lat: 39, lon: -97}, zoom: 3.3};
      viewRev++; refocus = false;
    }
    const layout = {
      map: {style: "carto-positron", center: view.center, zoom: view.zoom},
      showlegend: false,   // the panel's swatches are the legend
      hoverlabel: {align: "left", font: {size: 12}},
      uirevision: "v" + viewRev,   // keep the user's pan/zoom until we deliberately refocus
      margin: {l: 0, r: 0, t: 0, b: 0},
    };
    Plotly.react("map", traces, layout, {scrollZoom: true, displaylogo: false, responsive: true});
    syncLayers(f);
  }

  // ---- KPI tiles ----------------------------------------------------------------
  function pct(part, whole) {
    if (!whole) return "–";
    const v = 100 * part / whole;
    return v > 0 && v < 1 ? "<1% of shown" : `${fmt(v, 0)}% of shown`;
  }
  function drawKpis(f, res) {
    const place = f.state >= 0 ? PP.stateNames[f.state] : f.nerc >= 0 ? PP.nercs[f.nerc] : "United States";
    const tiles = [
      ["Plants shown", fmt(res.plants), place],
      ["Capacity shown", power(res.totalMw), "nameplate"],
    ];
    const nTicked = f.statuses.filter(Boolean).length;
    STATUS_KEYS.forEach((label, k) => {   // breakdown only matters when 2+ statuses are ticked
      if (f.statuses[k] && nTicked > 1) tiles.push([label, power(res.shownMw[k]),
        pct(res.shownMw[k], res.totalMw)]);
    });
    if (L && f.layers.has("lines")) {
      let n = 0, km = 0;
      lineClasses.forEach(c => { if (f.classes.has(c.name)) { n += c.n; km += c.km; } });
      tiles.push(["Transmission", `${fmt(km)} km`, `${fmt(n)} lines · nationwide`]);
    }
    $("kpis").innerHTML = tiles.map(([l, v, s]) =>
      `<div class="kpi"><div class="l">${l}</div><div class="v">${v}</div><div class="s">${s}</div></div>`).join("");
  }

  // ---- charts -------------------------------------------------------------------
  const TOP_STATES = 15;
  let stateOrder = [];   // state indices drawn in the bar chart (top -> bottom)

  function drawStateChart(f, rows) {
    let shown = rows.slice(0, TOP_STATES);
    if (f.state >= 0 && !shown.some(r => r.st === f.state)) {   // keep the chosen state visible
      const sel = rows.find(r => r.st === f.state);
      if (sel) shown = shown.slice(0, TOP_STATES - 1).concat(sel);
    }
    stateOrder = shown.map(r => r.st);
    const y = shown.map(r => r.code);
    const traces = PP.groups.map((g, k) => ({
      type: "bar", orientation: "h", name: g, y, x: shown.map(r => r.groupMw[k] / 1000),
      marker: {color: PP.colors[k], opacity: shown.map(r => f.state < 0 || r.st === f.state ? 1 : 0.3),
               line: {color: "#ffffff", width: 1}},
      customdata: shown.map(r => r.name),
      hovertemplate: `<b>%{customdata}</b><br>${g}: %{x:,.2f} GW<extra></extra>`,
    })).filter((t, k) => f.groups.has(k));
    $("stateNote").textContent = rows.length
      ? `Top ${shown.length} of ${rows.length} states by capacity shown${f.nerc >= 0 ? ` in ${PP.nercs[f.nerc]}` : ""}. Click a bar to focus a state.`
      : "No plants match the current filters.";
    Plotly.react("stateChart", traces, {
      barmode: "stack", height: 90 + 22 * Math.max(shown.length, 1), font: FONT,
      margin: {l: 40, r: 10, t: 50, b: 30}, bargap: 0.25,
      yaxis: {autorange: "reversed", tickfont: {size: 12}},
      xaxis: {title: {text: "GW", font: {size: 11}}, gridcolor: "#eeeeea", zeroline: false},
      showlegend: true, legend: {orientation: "h", x: 0, y: 1.0, yanchor: "bottom", font: {size: 11}, traceorder: "normal",
                                 itemclick: false, itemdoubleclick: false},
      plot_bgcolor: "#fff", paper_bgcolor: "#fff",
    }, PLOT_CFG);
  }

  function drawTechChart(f, res) {
    const items = PP.groups.map((g, k) => ({g, k, mw: res.groupMw[k], n: res.groupPlants[k]}))
      .filter(d => d.mw > 0).sort((a, b) => b.mw - a.mw);
    const place = f.state >= 0 ? PP.stateNames[f.state] : f.nerc >= 0 ? PP.nercs[f.nerc] : "the United States";
    $("techNote").textContent = items.length
      ? `Capacity and number of plants in ${place}. A plant with two technologies (e.g. solar + battery) counts once in each bar but once in the total.` : "";
    Plotly.react("techChart", [{
      type: "bar", orientation: "h", y: items.map(d => d.g), x: items.map(d => d.mw / 1000),
      marker: {color: items.map(d => PP.colors[d.k])},
      // Direct labels: capacity and facility count are the two headline numbers per technology
      text: items.map(d => `${power(d.mw)} · ${fmt(d.n)} plant${d.n === 1 ? "" : "s"}`),
      textposition: "outside", cliponaxis: false, textfont: {size: 11, color: "#55554f"},
      customdata: items.map(d => [fmt(d.n), fmt(100 * d.mw / (res.totalMw || 1), 1)]),
      hovertemplate: "<b>%{y}</b><br>%{x:,.2f} GW (%{customdata[1]}%)<br>%{customdata[0]} plants with this technology<extra></extra>",
    }], {
      height: 40 + 24 * Math.max(items.length, 1), font: FONT, margin: {l: 110, r: 130, t: 4, b: 30},
      yaxis: {autorange: "reversed"}, bargap: 0.3,
      xaxis: {title: {text: "GW", font: {size: 11}}, gridcolor: "#eeeeea", zeroline: false},
      plot_bgcolor: "#fff", paper_bgcolor: "#fff",
    }, PLOT_CFG);
  }

  // ---- table ----------------------------------------------------------------------
  let lastRows = [], lastStatuses = [];
  function drawTable(f, rows) {
    lastRows = rows; lastStatuses = f.statuses;
    // Per-status columns only add information when 2+ statuses are ticked
    const split = f.statuses.map(on => on && f.statuses.filter(Boolean).length > 1);
    const cols = STATUS_KEYS.map((l, k) => split[k] ? `<th>${l} (GW)</th>` : "").join("");
    const body = rows.map(r => `<tr data-st="${r.st}" class="${r.st === f.state ? "sel" : ""}">
        <td>${r.name}</td><td>${fmt(r.plants)}</td><td><b>${fmt(r.total / 1000, 2)}</b></td>
        ${r.mw.map((mw, k) => split[k] ? `<td>${fmt(mw / 1000, 2)}</td>` : "").join("")}
        <td>${r.top}</td></tr>`).join("");
    $("stateTable").innerHTML = `<thead><tr><th>State</th><th>Plants</th><th>Capacity shown (GW)</th>${cols}
      <th>Largest technology</th></tr></thead><tbody>${body}</tbody>`;
  }
  $("stateTable").addEventListener("click", e => {
    const tr = e.target.closest("tr[data-st]");
    if (tr) focusState(+tr.dataset.st);
  });
  $("download").onclick = () => {
    const head = ["state", "state_name", "plants", "capacity_shown_mw",
      ...STATUS_KEYS.filter((_, k) => lastStatuses[k]).map(l => l.toLowerCase().replace(/ /g, "_") + "_mw"),
      "largest_technology"];
    const lines = [head.join(",")].concat(lastRows.map(r => [r.code, `"${r.name}"`, r.plants, r.total.toFixed(1),
      ...r.mw.filter((_, k) => lastStatuses[k]).map(v => v.toFixed(1)), `"${r.top}"`].join(",")));
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([lines.join("\n")], {type: "text/csv"}));
    a.download = "capacity_by_state.csv"; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };

  function focusState(st) {
    $("state").value = String($("state").value === String(st) ? -1 : st);   // click again to clear
    refocus = true; schedule();
    $("map").scrollIntoView({behavior: "smooth", block: "center"});
  }

  // ---- plant search + detail card -------------------------------------------------
  const plantIdx = Core.plantIndex(PP);
  const byCode = new Map(plantIdx.map(p => [p.plant, p]));
  const R = PP.rows;

  $("search").addEventListener("input", e => {
    const q = e.target.value.trim().toLowerCase();
    const ul = $("results");
    if (q.length < 2) { ul.hidden = true; return; }
    const hits = [];
    for (const p of plantIdx) {
      if (p.key.includes(q)) hits.push(p);
      if (hits.length >= 8) break;
    }
    ul.innerHTML = hits.length ? "" : `<li class="meta">No matching plant</li>`;
    hits.forEach(p => {
      const li = document.createElement("li");
      li.tabIndex = 0;
      const total = p.rows.reduce((a, i) => a + R.mw.reduce((s, col) => s + col[i], 0), 0);
      li.innerHTML = `${Core.esc(p.name)} <span class="meta">${PP.states[R.st[p.rows[0]]]} · ${power(total)}</span>`;
      li.onclick = () => selectPlant(p.plant, true);
      li.onkeydown = ev => { if (ev.key === "Enter") selectPlant(p.plant, true); };
      ul.appendChild(li);
    });
    ul.hidden = false;
  });

  function selectPlant(code, zoom) {
    const p = byCode.get(code);
    if (!p) return;
    const i0 = p.rows[0];
    highlight = {lat: R.lat[i0], lon: R.lon[i0]};
    const headLines = R.head[i0].split("<br>");   // [name, location, utility, category, technology]
    const parts = p.rows.map(i => {
      const g = R.g[i];
      const caps = PP.statuses.map((s, k) => R.mw[k][i] > 0 ? `${power(R.mw[k][i])} ${s.label.toLowerCase()}` : null)
        .filter(Boolean).join(" · ");
      const tech = R.head[i].split("<br>")[4].replace("Technology: ", "");
      const tail = R.tail[i].split("<br>");
      return `<div class="row"><i class="sw" style="background:${PP.colors[g]}"></i><b>${PP.groups[g]}</b></div>
              <div class="det">${caps}<br>${tech}<br>${tail[0]}<br>${tail[1]}</div>`;
    }).join("");
    $("plantCard").innerHTML = `<button class="close" aria-label="Close">×</button>
      <h3>${Core.esc(p.name)}</h3><div class="det">${headLines[1]}<br>${headLines[2]}<br>
      ${R.tail[i0].split("<br>").slice(2).join("<br>")}</div>${parts}`;
    $("plantCard").hidden = false;
    $("plantCard").querySelector(".close").onclick = closeCard;
    $("results").hidden = true;
    if (zoom) { view = {center: {lat: R.lat[i0], lon: R.lon[i0]}, zoom: 10}; viewRev++; }
    schedule();
  }
  function closeCard() { $("plantCard").hidden = true; highlight = null; schedule(); }

  // ---- render loop ------------------------------------------------------------------
  let pending = false, eventsBound = false;
  function schedule() {
    if (pending) return;
    pending = true;
    requestAnimationFrame(() => { pending = false; render(); });
  }

  function render() {
    const f = filters();
    const res = Core.computePlants(PP, f);
    const rows = Core.stateRows(PP, res.byState);
    const [cLo, cHi] = [f.lo, f.hi];
    $("capLabel").textContent = `${cLo === 0 ? "0" : power(cLo)} – ${power(cHi)}`;
    drawKpis(f, res);
    drawMap(f, res);
    drawStateChart(f, rows);
    drawTechChart(f, res);
    drawTable(f, rows);
    if (!eventsBound) {   // Plotly attaches .on() after the first draw
      eventsBound = true;
      attachLayers();
      $("map").on("plotly_hover", () => { plantHover = true; tip.hidden = true; });
      $("map").on("plotly_unhover", () => { plantHover = false; });
      $("map").on("plotly_click", ev => {
        const pt = ev.points && ev.points[0];
        if (pt && pt.customdata !== undefined) selectPlant(R.plant[pt.customdata], false);
      });
      $("stateChart").on("plotly_click", ev => {
        const pt = ev.points && ev.points[0];
        if (pt) focusState(stateOrder[pt.pointIndex]);
      });
    }
  }
  render();
})();
