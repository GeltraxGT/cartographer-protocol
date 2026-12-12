# Cartographer Protocol

APIs map themselves. Live traffic draws the map, link hints in responses
mark unknown territory, budgeted explorers probe what traffic never
reaches, and entries go stale when the territory changes underneath.
The baseline is static docs frozen at t=0. Under churn, which map stays
accurate — and at what probe cost?

> Research example / simulation. Not a standard, not production service
> discovery. Probing unknown paths in a real system is scanner-shaped
> behaviour — see [SPEC.md](SPEC.md) for the abuse and privacy
> discussion before pointing anything like this at a real API.

**Live demo:** https://geltraxgt.github.io/cartographer-protocol/
(labelled in-browser simulation mirroring the rules)
**Spec:** [SPEC.md](SPEC.md) (RFC-style, explicitly not IETF)

![Demo](docs/screenshots/demo.png)
![Map being drawn](docs/screenshots/map.gif)

## How it works

- **Traffic observes.** Each tick, 20 observations land on endpoints
  with Zipf-like weights `1/(rank+1)`: a hot head seen constantly, a
  long tail almost never. Observing records the endpoint's version and
  refreshes confidence (half-life decay since last seen).
- **Link hints mark the unknown.** Every response links to two other
  endpoints. A link target that is not mapped (and not known dead)
  joins the unknown territory — the map knows what it does not know.
- **Explorers spend a budget.** Per tick the explorer may probe up to
  its budget: unknown territory first, then the stalest entries. A
  probe confirms the endpoint, or clears a phantom and marks the path
  dead. Probes are the cost.
- **Churn moves the territory.** Endpoints are added, removed and
  version-changed underneath both maps. The cartographer keeps
  redrawing; static docs stay frozen at tick 0.

Definitions: **coverage** = correctly mapped (exists, version matches)
÷ territory size. **Accuracy** = correctly mapped ÷ everything on the
map. **Phantom** = mapped paths that no longer exist.

## Benchmark (real run, `bench/results.json`)

200 ticks, 60 endpoints, seeds 1–5 averaged. Churn = per-tick
probability of each of add / remove / change.

| churn | explorer | cartographer cov / acc / phantom / probes | static docs cov / acc / phantom |
|---:|---:|---|---|
| 0.00 | 0 | 1.000 / 1.000 / 0.0 / 0 | 1.000 / 1.000 / 0.0 |
| 0.00 | 2 | 1.000 / 1.000 / 0.0 / 26.6 | 1.000 / 1.000 / 0.0 |
| 0.02 | 0 | 0.993 / 0.928 / 4.4 / 0 | 0.872 / 0.860 / 4.6 |
| 0.02 | 2 | 0.993 / **0.980 / 1.0** / 32.8 | 0.872 / 0.860 / 4.6 |
| 0.08 | 0 | 0.980 / 0.799 / 14.8 / 0 | 0.581 / 0.607 / 12.8 |
| 0.08 | 2 | 0.980 / **0.962 / 1.8** / 42.8 | 0.581 / 0.607 / 12.8 |

Honest reading:

- **Static docs rot under churn.** At churn 0.08 they cover 58% of the
  territory with 61% accuracy; the cartographer holds 98% coverage.
  At churn 0 static docs are perfect and free — if your API never
  changes, write the docs and stop.
- **Traffic alone saturates coverage.** At 20 observations/tick the
  explorer does not improve final coverage at all (0.993 with or
  without at churn 0.02). What explorers buy is **accuracy**: phantom
  entries fall 14.8 → 1.8 at high churn because probes clear the dead.
  Under sparse traffic (2/tick, tested in the core suite) explorers do
  win coverage too (≈0.96 vs ≈0.75 across seeds).
- **Probes are wasted when nothing moves.** At churn 0 the explorer
  spends 26.6 probes confirming a map that was already perfect.
  Budget should follow measured churn, not habit.
- **The phantom window is real.** Between a removal and the next probe
  of that path, the map confidently lists a dead endpoint; accuracy
  never reaches 1.0 under churn.

## Run it

```bash
git clone https://github.com/GeltraxGT/cartographer-protocol
cd cartographer-protocol
./bin/cartographer demo    # cartographer vs static summary
./bin/cartographer bench   # regenerate bench/results.json
./bin/cartographer map     # snapshot JSON of a short run
python3 -m unittest discover -s tests
```

Python 3.10+ stdlib only. Exit codes: 0 success, 2 usage, 1 refusal
(e.g. core absent — the bench never fabricates numbers).

## Layout

- `cartographer/core.py` — Territory, ApiMap, Explorer, StaticDocs,
  deterministic `simulate()`
- `SPEC.md` — observation model, unknown territory, probing budgets,
  staleness/confidence, abuse (poisoned links, probe amplification,
  traffic spoofing, explorer-as-scanner), privacy, honest limits
- `bench/bench.py` — churn × explorer-budget scenarios → `results.json`
- `web/` — self-contained demo, zero external resources
- `CONTRACT.md` — the binding build contract the slices were built to

## Honest limits

Simulation with toy endpoints and invented churn/traffic shapes;
parameters chosen for legibility, not fitted to a real API. Link hints
are assumed honest — poisoned links can send explorers anywhere
(discussed in SPEC, not solved). Traffic metadata is sensitive;
observing it has privacy cost this model ignores. Version equality is
the only correctness notion; semantics, auth and payload shape are out
of scope. The demo mirrors the rules in JavaScript, it is not the
Python core.

## Future work

Churn-adaptive probe budgets, confidence-weighted exploration,
multi-observer map merging with disagreement, signed link hints,
second implementation against SPEC.

MIT licence.
