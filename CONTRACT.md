# CONTRACT — Cartographer Protocol (binding)

GeltraxGT only. Python stdlib only. No backdating, no credentials.
Every PR merges only after green CI (Python 3.10 + 3.12, unittest).
Honest numbers only: benchmark/demo results are generated from the merged
core at integration, never fabricated in a slice.

## Idea
APIs map themselves. Live traffic draws the map (observed endpoints),
link hints in responses mark unknown territory, budgeted explorers probe
uncharted/stale endpoints, and entries go stale when the territory
changes. Baseline: static docs frozen at t=0. Question: under churn,
which map stays accurate and complete, and at what probe cost?

## Slice A — core (`cartographer/core.py`, `cartographer/__init__.py`,
## `tests/test_core.py`)
Exact public API (other slices depend on these names):

- `@dataclass(frozen=True) Endpoint(path: str, method: str = "GET",
  version: int = 1, links: tuple[str, ...] = ())`
- `Territory(endpoints=())`: ground truth. `.endpoints: dict[str, Endpoint]`,
  `.add(ep)`, `.remove(path) -> bool`, `.change(path) -> Endpoint`
  (bumps version, keeps links), `.paths() -> list[str]` (sorted),
  `len()`, `path in territory`.
- `MapEntry` dataclass: `path, version, first_seen, last_seen, count,
  confirmed: bool` and `.confidence(tick, half_life=50) -> float`
  (1.0 fresh, decays with age since last_seen).
- `ApiMap(stale_after: int = 50)`:
  - `.entries: dict[str, MapEntry]`, `.unknown: set[str]`,
    `.dead: set[str]` (probed, not there), `.probes: int`
  - `.observe(ep: Endpoint, tick: int)`: create/update entry (version
    refreshed, count+1, confirmed=True); every `ep.links` target that is
    not mapped and not dead joins `.unknown`; observing removes path
    from unknown/dead.
  - `.probe_result(path, ep_or_none, tick)`: probes+1; if ep, observe
    semantics; if None, drop any entry (phantom cleared), remove from
    unknown, add to dead.
  - `.coverage(territory) -> float`: correctly-mapped (exists + version
    matches) / len(territory); 0.0 if territory empty.
  - `.accuracy(territory) -> float`: correctly-mapped / len(entries);
    1.0 if no entries (vacuous, document it).
  - `.phantom(territory) -> list[str]`: mapped paths no longer existing.
  - `.stale(tick) -> list[str]`: mapped paths with
    `tick - last_seen > stale_after`, stalest first.
  - `.snapshot(tick) -> dict`: JSON-able {entries:[...sorted by path,
    each with confidence], unknown: sorted list, dead: sorted list,
    probes}.
- `Explorer(budget: int = 2)`: `.choose(api_map, tick) -> list[str]`
  at most budget paths: unknown territory first (sorted for
  determinism), then stalest mapped entries; never duplicates.
  budget 0 -> [].
- `StaticDocs(territory)`: frozen snapshot of path->version at
  construction. `.coverage(territory)`, `.accuracy(territory)`,
  `.phantom(territory)` with same definitions as ApiMap.
- `simulate(seed=42, ticks=200, n_endpoints=60, churn=0.02,
  explorer_budget=2, traffic_per_tick=20, stale_after=50) -> dict`:
  deterministic (`random.Random(seed)` only; no time/hash ordering).
  Territory: paths `/r0`..`/r{n-1}`, each links to 2 others
  (deterministic). Traffic: Zipf-like weights 1/(rank+1) over current
  endpoints, `traffic_per_tick` observations/tick. Churn: each tick
  with prob `churn` per event type — add a new endpoint (fresh path,
  links into existing), remove a random endpoint, change a random
  endpoint's version (independent rolls; guard empty territory).
  Order per tick: churn, traffic, explorer probes (probe_result against
  territory truth). StaticDocs frozen before tick 0.
  Returns JSON-able dict:
  `{"params": {...all args...},
    "cartographer": {"coverage","accuracy","phantom": int,
      "stale": int, "unknown": int, "mapped": int, "probes": int},
    "static": {"coverage","accuracy","phantom": int, "mapped": int},
    "series": [{"tick","coverage","accuracy","static_coverage",
      "static_accuracy"} every 10 ticks incl. final]}`
  Floats rounded to 4 dp in summary/series.
- `cartographer/__init__.py` re-exports Endpoint, Territory, ApiMap,
  MapEntry, Explorer, StaticDocs, simulate.
- Tests: observe/unknown links, probe dead clears phantom, stale order,
  confidence decay, explorer priority+budget, static docs decay under
  manual churn, simulate determinism (same seed identical, JSON-able),
  explorer beats no-explorer coverage under churn (seeded, check it
  actually holds before asserting), coverage/accuracy edge cases.

## Slice B — SPEC + bench + CLI (`SPEC.md`, `bench/bench.py`,
## `bin/cartographer`, `tests/test_bench_cli.py`)
- `SPEC.md` RFC-style, explicitly not IETF: observation model, unknown
  territory from link hints, explorer probing + budgets, staleness and
  confidence decay, map accuracy/coverage definitions, churn, abuse
  (poisoned links, probe amplification/SSRF-shaped risk, traffic
  spoofing, explorer as scanner), privacy (traffic metadata), honest
  limits. No invented results in SPEC.
- `bench/bench.py`: `run() -> dict` scenarios over simulate():
  churn in {0.0, 0.02, 0.08} x explorer_budget in {0, 2}, seeds
  [1,2,3,4,5] averaged (coverage/accuracy/phantom/probes for
  cartographer + static), ticks=200. `main()` writes
  `bench/results.json` (sorted keys, indent 2) and prints a table.
  If core import fails: print refusal to stderr, exit 1 — never
  fabricate. Do NOT commit results.json in the slice (integration
  generates it against merged core); if you generate locally to test,
  delete before commit.
- `bin/cartographer` executable (mode 100755 in git): subcommands
  `demo` (simulate default, print cartographer vs static summary),
  `bench` (delegate to bench), `map` (print snapshot JSON of a short
  run — build via simulate internals or a small direct Territory/ApiMap
  walk if core present). Exit 0 success, 2 usage error, 1 runtime/
  core-absent refusal. Works from a fresh clone: resolve repo root from
  script location, insert into sys.path.
- Tests: bench run() shape with core present (skip cleanly if absent),
  CLI usage exit 2, demo exit 0 or clean refusal.

## Slice C — demo (`web/index.html`, `web/map.js`, `tests/test_demo.py`)
- Self-contained, zero external resources. Labelled in-browser
  simulation (mirrors the rules, not the Python core byte-for-byte).
- Visual: territory grid/map of endpoints — mapped (solid), unknown
  territory (hatched/outlined, from link hints), stale (amber),
  phantom (crossed) — state in words/symbols, not colour alone.
  Traffic pulses draw the map; explorer probes sweep unknown/stale.
  Counters: coverage, accuracy, unknown, phantom, probes; static-docs
  coverage/accuracy beside them for contrast. Controls: churn slider,
  explorer toggle/budget, pause/reset. Loading state, keyboard support,
  prefers-reduced-motion, status line in words.
- Tests: files exist, no external URLs (http/https src/href), honest
  simulation label present, key element ids present.

## Integration (coordinator)
Merge slices after green CI; run bench -> bench/results.json; drive
demo in headless Chromium (unique port), screenshots + GIF under
docs/screenshots/; full README with real numbers, honest losses
(e.g. probe cost, phantom window, Zipf tail never observed, static
docs fine when churn=0 — whatever the numbers say); exec-bit check;
fresh-clone tests; CI green on final main; Pages 200 by curl.
