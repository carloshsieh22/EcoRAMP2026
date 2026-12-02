// Pure logic for the infrastructure map: no DOM, no Plotly. ui.js calls it on every
// filter change; tests can load it in node (module.exports at the bottom).
const Core = (() => {
  // Intl.NumberFormat instances are reused: toLocaleString per call is ~50x slower
  const NF = [0, 1, 2].map(d => new Intl.NumberFormat("en-US", {minimumFractionDigits: d, maximumFractionDigits: d}));
  const fmt = (x, d = 0) => NF[d].format(x);
  const esc = s => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;");

  // Smart MW / GW label
  function power(mw) {
    if (mw >= 1000) return `${fmt(mw / 1000, 1)} GW`;
    if (mw >= 10) return `${fmt(mw, 0)} MW`;
    return `${fmt(mw, 1)} MW`;
  }

  // Slider positions are log10(MW); the far-left position means 0.
  function capBounds(logLo, logHi, logMin) {
    return [logLo <= logMin ? 0 : Math.pow(10, logLo), Math.pow(10, logHi)];
  }

  // ---- transmission lines ------------------------------------------------------
  // Decoded once into one GeoJSON FeatureCollection that ui.js hands straight to the
  // map engine (MapLibre). Lines never go through Plotly traces: re-sending ~350k
  // vertices on every filter change is what made the page slow. Each feature only
  // carries {c: class index, i: line index}; hover text is built on demand.
  function linesGeoJSON(L) {
    const features = [];
    const classes = L.data.map((c, ci) => {
      let k = 0, cur = -1, parts = null;
      const flush = () => { if (parts) features.push({type: "Feature", id: features.length,
        properties: {c: ci, i: cur},
        geometry: parts.length === 1 ? {type: "LineString", coordinates: parts[0]}
                                     : {type: "MultiLineString", coordinates: parts}}); };
      for (let p = 0; p < c.nv.length; p++) {
        if (c.pl[p] !== cur) { flush(); cur = c.pl[p]; parts = []; }   // parts of a line are consecutive
        const coords = [];
        let x = 0, y = 0;
        for (let v = 0; v < c.nv[p]; v++) {
          x += c.xy[k++]; y += c.xy[k++];
          coords.push([x / L.scale, y / L.scale]);
        }
        parts.push(coords);
      }
      flush();
      return {name: c.name, color: c.color, width: c.width,
              n: c.km.length, km: c.km.reduce((a, b) => a + b, 0)};
    });
    return {fc: {type: "FeatureCollection", features}, classes};
  }

  // Hover / tooltip HTML for line i of class ci
  function lineHover(L, ci, i) {
    const c = L.data[ci];
    const kv = c.kv[i] === null ? c.name : `${c.kv[i]} kV`;
    const subs = [c.s1[i], c.s2[i]].filter(s => s !== null).map(esc).join(" – ") || "n/a";
    const owner = c.own[i] >= 0 ? esc(L.owners[c.own[i]]) : "n/a";
    return `<b>${kv}${c.name === "DC" ? " DC" : ""} transmission line</b>`
         + `${c.inf[i] === 1 ? " (voltage inferred)" : ""}<br>`
         + `Owner: ${owner}<br>Substations: ${subs}<br>`
         + `Length: ${fmt(c.km[i], 1)} km${c.ug[i] ? " · underground" : ""}<br>`
         + `Status: ${c.st[i]}`;
  }

  // ---- plants: filter + aggregate -------------------------------------------
  const hoverCache = new WeakMap();   // payload -> statusMask -> [hover per row]

  // f = {statuses: [bool,...], groups: Set<groupIdx>, lo, hi, state: idx|-1, nerc: idx|-1}
  // Returns map points per group, KPI totals, and breakdowns. Every plant count
  // uses unique plant codes, so multi-technology plants are never double counted.
  // byState ignores the state filter (so the chart/table keep context and can
  // highlight the chosen state); everything else respects all filters.
  function computePlants(PP, f) {
    const R = PP.rows, nG = PP.groups.length, nS = PP.statuses.length;
    const points = PP.groups.map(() => ({lat: [], lon: [], text: [], opacity: [], row: []}));
    const shownMw = new Array(nS).fill(0);
    const plants = new Set();
    const groupMw = new Array(nG).fill(0);
    const groupPlants = PP.groups.map(() => new Set());
    const byState = new Map();   // stateIdx -> {plants:Set, mw:[nS], groupMw:[nG]}
    let minLat = 90, maxLat = -90, minLon = 180, maxLon = -180;
    // Hover text depends only on the row and which statuses are ticked: build each once
    const maskKey = f.statuses.map(Number).join("");
    const cache = hoverCache.get(PP) || new Map();
    hoverCache.set(PP, cache);
    if (!cache.has(maskKey)) cache.set(maskKey, new Array(R.g.length));
    const hover = cache.get(maskKey);

    for (let i = 0; i < R.g.length; i++) {
      const g = R.g[i];
      if (!f.groups.has(g)) continue;
      if (f.nerc >= 0 && R.ne[i] !== f.nerc) continue;
      let cap = 0;
      for (let s = 0; s < nS; s++) if (f.statuses[s]) cap += R.mw[s][i];
      if (cap <= 0 || cap < f.lo || cap > f.hi) continue;

      // state breakdown (context: ignores the state filter)
      let e = byState.get(R.st[i]);
      if (!e) byState.set(R.st[i], e = {plants: new Set(), mw: new Array(nS).fill(0), groupMw: new Array(nG).fill(0)});
      e.plants.add(R.plant[i]); e.groupMw[g] += cap;
      for (let s = 0; s < nS; s++) if (f.statuses[s]) e.mw[s] += R.mw[s][i];

      if (f.state >= 0 && R.st[i] !== f.state) continue;

      plants.add(R.plant[i]);
      groupMw[g] += cap; groupPlants[g].add(R.plant[i]);
      for (let s = 0; s < nS; s++) if (f.statuses[s]) shownMw[s] += R.mw[s][i];

      const lat = R.lat[i], lon = R.lon[i];
      minLat = Math.min(minLat, lat); maxLat = Math.max(maxLat, lat);
      minLon = Math.min(minLon, lon); maxLon = Math.max(maxLon, lon);

      const p = points[g];
      p.lat.push(lat); p.lon.push(lon); p.row.push(i);
      // Faded when none of the plant's capacity in this group is operating
      p.opacity.push(R.mw[0][i] > 0 ? 0.85 : 0.35);
      p.text.push(hover[i] || (hover[i] = R.head[i] + "<br>" + capacityLine(PP, i, f.statuses) + "<br>" + R.tail[i]));
    }
    return {
      points, plants: plants.size, shownMw, totalMw: shownMw.reduce((a, b) => a + b, 0),
      groupMw, groupPlants: groupPlants.map(s => s.size), byState,
      bounds: plants.size ? [minLon, minLat, maxLon, maxLat] : null,
    };
  }

  // "Capacity: 676 MW — 650 MW operating · 26 MW standby"; marks statuses hidden by filter
  function capacityLine(PP, i, statuses) {
    const parts = [];
    let total = 0;
    PP.statuses.forEach((s, k) => {
      const mw = PP.rows.mw[k][i];
      total += mw;
      if (mw > 0) parts.push(`${power(mw)} ${s.label.toLowerCase()}${statuses[k] ? "" : " (hidden)"}`);
    });
    return `Capacity: ${power(total)} — ${parts.join(" · ")}`;
  }

  // Rows for the state chart/table, sorted by capacity shown (descending)
  function stateRows(PP, byState) {
    return [...byState.entries()].map(([st, e]) => {
      const total = e.mw.reduce((a, b) => a + b, 0);
      const top = e.groupMw.indexOf(Math.max(...e.groupMw));
      return {st, code: PP.states[st], name: PP.stateNames[st], plants: e.plants.size,
              mw: e.mw, total, groupMw: e.groupMw, top: PP.groups[top]};
    }).sort((a, b) => b.total - a.total);
  }

  // Map view (centre + zoom) that fits [minLon, minLat, maxLon, maxLat] in a w x h px map
  function fitView(bounds, w, h) {
    const [x0, y0, x1, y1] = bounds;
    const merc = lat => Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI / 180) / 2));
    const lonSpan = Math.max(x1 - x0, 0.02), ySpan = Math.max(merc(y1) - merc(y0), 0.0004);
    // MapLibre zoom levels are defined on 512 px tiles (not the classic 256 px)
    const zx = Math.log2((w / 512) * 360 / lonSpan), zy = Math.log2((h / 512) * 2 * Math.PI / ySpan);
    const zoom = Math.max(1, Math.min(10, Math.min(zx, zy) - 0.15));
    const midY = (merc(y0) + merc(y1)) / 2;
    const lat = (2 * Math.atan(Math.exp(midY)) - Math.PI / 2) * 180 / Math.PI;
    return {center: {lat, lon: (x0 + x1) / 2}, zoom};
  }

  // [minLon, minLat, maxLon, maxLat] of a GeoJSON (Multi)Polygon
  function geoBounds(geom) {
    let x0 = 180, y0 = 90, x1 = -180, y1 = -90;
    const polys = geom.type === "Polygon" ? [geom.coordinates] : geom.coordinates;
    polys.forEach(poly => poly[0].forEach(([x, y]) => {
      if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
    }));
    return [x0, y0, x1, y1];
  }

  // A world-sized polygon with the given (Multi)Polygon cut out as holes: drawn
  // semi-opaque, it fades everything outside the selected state, ocean included.
  function maskOutside(geom) {
    const world = [[-180, -85], [180, -85], [180, 85], [-180, 85], [-180, -85]];
    const holes = !geom ? [] : (geom.type === "Polygon" ? [geom.coordinates] : geom.coordinates).map(p => p[0]);
    return {type: "Feature", properties: {}, geometry: {type: "Polygon", coordinates: [world, ...holes]}};
  }

  // Unique plants for search: [{plant, name, rows:[...]}]
  function plantIndex(PP) {
    const m = new Map();
    PP.rows.plant.forEach((code, i) => {
      if (!m.has(code)) m.set(code, {plant: code, name: PP.rows.name[i], key: PP.rows.name[i].toLowerCase(), rows: []});
      m.get(code).rows.push(i);
    });
    return [...m.values()];
  }

  return {fmt, esc, power, capBounds, geoBounds, maskOutside, linesGeoJSON, lineHover, computePlants, stateRows, fitView, plantIndex};
})();

if (typeof module !== "undefined") module.exports = Core;
