"use strict";
/* Cartographer Protocol — in-browser simulation.
   Mirrors the protocol rules from CONTRACT.md / SPEC.md in JavaScript:
   Zipf-like traffic, churn (add/remove/change), link-hint unknown
   territory, budgeted explorer probes, staleness. It is a labelled
   simulation for illustration, not the Python core. Zero network,
   zero external resources. */

(function () {
  var N_ENDPOINTS = 60;
  var TRAFFIC_PER_TICK = 20;
  var STALE_AFTER = 50;
  var TICK_MS = 450;
  var SEED = 42;

  var reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

  /* Deterministic RNG (mulberry32) so reset replays the same territory. */
  function mulberry32(seed) {
    var a = seed >>> 0;
    return function () {
      a |= 0; a = (a + 0x6d2b79f5) | 0;
      var t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  var els = {};
  ["loading", "app", "grid", "status", "log", "tick", "territory-size",
   "coverage", "accuracy", "unknown", "phantom", "probes", "mapped",
   "stale", "static-coverage", "static-accuracy",
   "churn", "churn-value", "explorer-toggle", "explorer-budget",
   "explorer-budget-value", "pause", "step", "reset"].forEach(function (id) {
    els[id] = document.getElementById(id);
  });

  var rng, territory, entries, unknown, dead, probes, staticDocs;
  var tick, nextId, timer, paused, logLines;

  function sortedPaths(map) {
    return Array.from(map.keys()).sort(function (a, b) {
      return (parseInt(a.slice(2), 10) || 0) - (parseInt(b.slice(2), 10) || 0);
    });
  }

  function pick(arr) { return arr[Math.floor(rng() * arr.length)]; }

  function makeLinks(exclude) {
    var paths = sortedPaths(territory).filter(function (p) { return p !== exclude; });
    if (!paths.length) return [];
    var a = pick(paths), b = pick(paths);
    return a === b ? [a] : [a, b];
  }

  function reset() {
    rng = mulberry32(SEED);
    territory = new Map();       // path -> {version, links[]}  (ground truth)
    entries = new Map();         // path -> {version, firstSeen, lastSeen, count}
    unknown = new Set();         // link-hinted, unconfirmed
    dead = new Set();            // probed, not there
    probes = 0;
    tick = 0;
    nextId = N_ENDPOINTS;
    logLines = [];
    for (var i = 0; i < N_ENDPOINTS; i++) {
      territory.set("/r" + i, { version: 1, links: [] });
    }
    territory.forEach(function (ep, path) { ep.links = makeLinks(path); });
    /* Static docs: frozen snapshot of path -> version before tick 0. */
    staticDocs = new Map();
    territory.forEach(function (ep, path) { staticDocs.set(path, ep.version); });
    render(new Set(), new Set(),
      "Tick 0: territory of " + territory.size + " endpoints surveyed; " +
      "the map is blank and static docs are frozen. Traffic will draw it.");
  }

  function observe(path) {
    var ep = territory.get(path);
    if (!ep) return;
    var e = entries.get(path);
    if (e) { e.version = ep.version; e.lastSeen = tick; e.count += 1; }
    else entries.set(path, { version: ep.version, firstSeen: tick, lastSeen: tick, count: 1 });
    unknown.delete(path);
    dead.delete(path);
    ep.links.forEach(function (target) {
      if (!entries.has(target) && !dead.has(target)) unknown.add(target);
    });
  }

  function probeResult(path) {
    probes += 1;
    if (territory.has(path)) { observe(path); return true; }
    entries.delete(path);        // phantom cleared
    unknown.delete(path);
    dead.add(path);
    return false;
  }

  function churnStep(events) {
    var rate = parseFloat(els.churn.value);
    if (rng() < rate) {          // add a fresh endpoint, links into existing
      var path = "/r" + nextId++;
      territory.set(path, { version: 1, links: makeLinks(path) });
      events.push("churn added " + path);
    }
    if (rng() < rate && territory.size > 1) {   // remove a random endpoint
      var gone = pick(sortedPaths(territory));
      territory.delete(gone);
      events.push("churn removed " + gone +
        (entries.has(gone) ? " (now a phantom ✕ on the map)" : ""));
    }
    if (rng() < rate && territory.size) {       // change a version
      var changed = pick(sortedPaths(territory));
      territory.get(changed).version += 1;
      events.push("churn changed " + changed + " to v" + territory.get(changed).version +
        (entries.has(changed) ? " (map copy is out of date)" : ""));
    }
  }

  function trafficStep(pulsed) {
    /* Zipf-like weights 1/(rank+1) over current endpoints, sorted. */
    var paths = sortedPaths(territory);
    if (!paths.length) return 0;
    var weights = paths.map(function (_, rank) { return 1 / (rank + 1); });
    var total = weights.reduce(function (s, w) { return s + w; }, 0);
    for (var i = 0; i < TRAFFIC_PER_TICK; i++) {
      var roll = rng() * total, acc = 0, chosen = paths[paths.length - 1];
      for (var j = 0; j < paths.length; j++) {
        acc += weights[j];
        if (roll <= acc) { chosen = paths[j]; break; }
      }
      observe(chosen);
      pulsed.add(chosen);
    }
    return TRAFFIC_PER_TICK;
  }

  function explorerStep(probed, events) {
    if (!els["explorer-toggle"].checked) return 0;
    var budget = parseInt(els["explorer-budget"].value, 10) || 0;
    if (budget <= 0) return 0;
    /* Unknown territory first (sorted, deterministic), then stalest. */
    var queue = Array.from(unknown).sort(function (a, b) {
      return (parseInt(a.slice(2), 10) || 0) - (parseInt(b.slice(2), 10) || 0);
    });
    var stale = Array.from(entries.keys())
      .filter(function (p) { return tick - entries.get(p).lastSeen > STALE_AFTER; })
      .sort(function (a, b) { return entries.get(a).lastSeen - entries.get(b).lastSeen; });
    queue = queue.concat(stale);
    var done = 0, seen = new Set();
    for (var i = 0; i < queue.length && done < budget; i++) {
      var path = queue[i];
      if (seen.has(path)) continue;
      seen.add(path);
      var alive = probeResult(path);
      probed.add(path);
      done += 1;
      events.push("explorer probed " + path + (alive ? " — confirmed ●" : " — dead †, phantom cleared"));
    }
    return done;
  }

  function metrics(mapLike) {
    /* mapLike: Map path -> version. Same definitions as the core. */
    var correct = 0, phantom = 0;
    mapLike.forEach(function (version, path) {
      var ep = territory.get(path);
      if (ep && ep.version === version) correct += 1;
      if (!ep) phantom += 1;
    });
    return {
      coverage: territory.size ? correct / territory.size : 0,
      accuracy: mapLike.size ? correct / mapLike.size : 1,
      phantom: phantom, mapped: mapLike.size, correct: correct
    };
  }

  function cellState(path) {
    var ep = territory.get(path), e = entries.get(path);
    if (e && !ep) return ["phantom", "✕ phantom", "gone"];
    if (e && ep && e.version !== ep.version) return ["stale", "◐ outdated", "map v" + e.version + " ≠ v" + ep.version];
    if (e && tick - e.lastSeen > STALE_AFTER) return ["stale", "◐ stale", "v" + e.version + " · unseen " + (tick - e.lastSeen) + "t"];
    if (e) return ["mapped", "● mapped", "v" + e.version + " · seen " + e.count + "×"];
    if (unknown.has(path)) return ["unknown", "? unknown", "link hint only"];
    if (dead.has(path)) return ["dead", "† dead", "probed, absent"];
    return ["undiscovered", "○ unseen", "unrevealed"];
  }

  function pct(x) { return Math.round(x * 100) + "%"; }

  function render(pulsed, probed, statusText) {
    var entryVersions = new Map();
    entries.forEach(function (e, p) { entryVersions.set(p, e.version); });
    var m = metrics(entryVersions);
    var s = metrics(staticDocs);
    var staleCount = 0;
    entries.forEach(function (e) { if (tick - e.lastSeen > STALE_AFTER) staleCount += 1; });

    els.coverage.textContent = pct(m.coverage);
    els.accuracy.textContent = entries.size ? pct(m.accuracy) : "—";
    els.unknown.textContent = String(unknown.size);
    els.phantom.textContent = String(m.phantom);
    els.probes.textContent = String(probes);
    els.mapped.textContent = String(entries.size);
    els.stale.textContent = String(staleCount);
    els["static-coverage"].textContent = pct(s.coverage);
    els["static-accuracy"].textContent = pct(s.accuracy);
    els.tick.textContent = String(tick);
    els["territory-size"].textContent =
      "(" + territory.size + " endpoints exist; " + entries.size + " on the map)";
    els.status.textContent = statusText;

    var all = new Set();
    territory.forEach(function (_, p) { all.add(p); });
    entries.forEach(function (_, p) { all.add(p); });
    unknown.forEach(function (p) { all.add(p); });
    dead.forEach(function (p) { all.add(p); });
    var ordered = Array.from(all).sort(function (a, b) {
      return (parseInt(a.slice(2), 10) || 0) - (parseInt(b.slice(2), 10) || 0);
    });

    var html = "";
    ordered.forEach(function (path) {
      var st = cellState(path);
      var cls = "cell " + st[0];
      if (!reducedMotion.matches && pulsed.has(path)) cls += " pulse";
      if (!reducedMotion.matches && probed.has(path)) cls += " probed";
      html += '<div class="' + cls + '" title="' + path + " — " + st[1] + ", " + st[2] + '">' +
        '<span class="path">' + path + "</span>" +
        '<span class="state">' + st[1] + "</span>" +
        '<span class="ver">' + st[2] + "</span></div>";
    });
    els.grid.innerHTML = html;

    els.log.innerHTML = logLines.slice(-8).reverse().map(function (line) {
      return "<li>" + line + "</li>";
    }).join("");
  }

  function step() {
    tick += 1;
    var events = [], pulsed = new Set(), probed = new Set();
    churnStep(events);                       // order per tick: churn,
    var observed = trafficStep(pulsed);      // traffic,
    var probedCount = explorerStep(probed, events);  // explorer probes.
    events.forEach(function (e) { logLines.push("tick " + tick + ": " + e); });
    var entryVersions = new Map();
    entries.forEach(function (e, p) { entryVersions.set(p, e.version); });
    var m = metrics(entryVersions), s = metrics(staticDocs);
    var status = "Tick " + tick + ": " + observed + " traffic observations, " +
      probedCount + " explorer probe" + (probedCount === 1 ? "" : "s") +
      (events.length ? "; " + events.join("; ") : "; no churn this tick") +
      ". Coverage " + pct(m.coverage) + " vs static docs " + pct(s.coverage) +
      "; " + unknown.size + " unknown, " + m.phantom + " phantom, " +
      probes + " probes spent in total.";
    render(pulsed, probed, status);
  }

  function setPaused(value) {
    paused = value;
    els.pause.textContent = paused ? "Resume" : "Pause";
    els.pause.setAttribute("aria-pressed", String(paused));
    if (paused && timer) { clearInterval(timer); timer = null; }
    if (!paused && !timer) timer = setInterval(step, TICK_MS);
  }

  function syncControlLabels() {
    els["churn-value"].textContent = Math.round(parseFloat(els.churn.value) * 100) + "%";
    els["explorer-budget-value"].textContent = els["explorer-budget"].value;
  }

  els.churn.addEventListener("input", syncControlLabels);
  els["explorer-budget"].addEventListener("input", syncControlLabels);
  els.pause.addEventListener("click", function () { setPaused(!paused); });
  els.step.addEventListener("click", function () { setPaused(true); step(); });
  els.reset.addEventListener("click", function () { reset(); });

  document.addEventListener("keydown", function (ev) {
    if (ev.metaKey || ev.ctrlKey || ev.altKey) return;
    var tag = (ev.target && ev.target.tagName) || "";
    if (tag === "TEXTAREA" || (tag === "INPUT" && ev.target.type === "text")) return;
    var key = ev.key.toLowerCase();
    if (key === "p") { setPaused(!paused); }
    else if (key === "s") { setPaused(true); step(); }
    else if (key === "r") { reset(); }
    else if (key === "e") { els["explorer-toggle"].checked = !els["explorer-toggle"].checked; }
    else return;
    ev.preventDefault();
  });

  /* Loading state first, then reveal and start surveying. */
  syncControlLabels();
  window.requestAnimationFrame(function () {
    reset();
    els.loading.hidden = true;
    els.app.hidden = false;
    setPaused(false);
  });
})();
