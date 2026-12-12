# Cartographer Protocol — Specification

**Status:** Research example / simulation. This document is written in an
RFC style for readability. It is **not** an IETF RFC, not a standard,
not a production service-discovery protocol, and not a proposal to any
standards body. No results are claimed here; benchmark numbers, if any,
are generated from the merged implementation at integration time and
live outside this specification.

## 1. Introduction

API documentation is usually a snapshot: correct, at best, on the day it
was written. The territory — the set of endpoints that actually exist,
at the versions they actually run — keeps moving underneath it.
Endpoints are added, removed, and changed. A frozen map does not notice.

The Cartographer Protocol explores the opposite arrangement: the map is
drawn continuously from evidence.

- **Live traffic draws the map.** Every observed request/response
  confirms an endpoint exists, at a version, at a tick.
- **Link hints mark unknown territory.** Responses that reference other
  endpoints (hypermedia links, `Link` headers, related-resource fields)
  name places the map has heard of but never confirmed.
- **Budgeted explorers probe the uncharted.** A prober spends a small,
  explicit budget per tick checking unknown and stale entries against
  reality.
- **Entries go stale.** An entry not seen for a long time is not
  deleted; it is marked stale and its confidence decays, because the
  territory may have changed while nobody was looking.

The question the accompanying simulation asks: under churn, which map —
the living one or static docs frozen at t=0 — stays accurate and
complete, and at what probe cost?

## 2. Terminology

- **Territory** — ground truth: the set of endpoints that exist now,
  each with a path, method, version, and outgoing links. Only the
  simulation (or a prober, indirectly) knows the territory.
- **Endpoint** — one resource: `path`, `method` (default `GET`),
  `version` (integer, default 1), and `links`, a tuple of paths this
  endpoint references.
- **Map** — a client's belief about the territory, built from
  observations and probes. The map is not the territory.
- **Map entry** — one believed endpoint: path, last observed version,
  first/last seen ticks, observation count, a `confirmed` flag, and a
  confidence that decays with age.
- **Unknown territory** — paths named by link hints that are neither
  mapped nor known-dead. Heard of, never confirmed.
- **Dead** — paths that were probed and found not to exist. Remembered
  so the explorer does not spend budget re-probing them, and so later
  link hints to them do not re-open them as unknown.
- **Phantom** — a mapped entry whose path no longer exists in the
  territory. The map believes in something that is gone.
- **Stale** — a mapped entry whose last observation is older than a
  threshold (`stale_after` ticks). Stale is a statement about the
  map's evidence, not about the territory.
- **Explorer** — the budgeted prober that chooses which unknown or
  stale paths to check next.
- **Tick** — one discrete step of simulated time. The model is
  deliberately tick-based; it makes no claims about wall-clock rates.
- **Static docs** — the baseline: a frozen path→version snapshot taken
  before tick 0, never updated.

## 3. Observation model

Observation is passive and free: it costs no probes.

When an endpoint is observed at a tick:

1. Its map entry is created or refreshed: version set to the observed
   version, `last_seen` set to the tick, count incremented,
   `confirmed` set.
2. The path leaves unknown territory and the dead set — direct evidence
   outranks hints and old probe results.
3. Every link target in the observed endpoint that is neither mapped
   nor dead joins unknown territory.

Three consequences follow from these rules, and they are features, not
accidents:

- **Observation only covers visited places.** Traffic is skewed (the
  simulation uses Zipf-like weights, §8), so popular endpoints are
  confirmed constantly and the long tail may never be observed at all.
  A map drawn from traffic alone is a map of where people go.
- **Links are hints, not facts.** A link target may not exist, may have
  moved, or may be a trap (§9). Unknown territory is a to-do list, not
  knowledge.
- **Removal is invisible to observation.** Nobody observes an endpoint
  that is gone; they observe its absence only by failing to see it.
  Phantoms therefore persist until a probe clears them or staleness
  makes them suspect. There is an unavoidable phantom window between
  a removal and its discovery.

## 4. Unknown territory

Unknown territory is the set difference between "named by a link hint"
and "mapped or dead". It grows when traffic touches endpoints that
link outward, and shrinks when paths are observed, probed successfully
(becoming mapped), or probed and found dead.

Unknown territory is the explorer's first priority (§5) because it is
the only place completeness can grow: probing a mapped entry can only
confirm or correct what the map already believes, while probing an
unknown path can extend the map.

A path that is probed and found not to exist moves to the dead set,
not back to unknown. Without that memory, a single dangling link would
consume explorer budget forever. The cost of remembering is symmetric:
if a dead path later comes into existence, link hints will not re-open
it, and only direct traffic observation revives it. Implementations
that care about resurrection need a dead-entry expiry; this
specification's reference model does not have one, and says so (§11).

## 5. Explorer probing and budgets

The explorer is active and costs budget. Per tick it may probe at most
`budget` paths (reference default: 2; budget 0 disables exploration
entirely, which is the no-explorer control condition).

Choice order, deterministic so runs are reproducible:

1. Unknown territory first, in sorted path order.
2. Then mapped entries, stalest first (oldest `last_seen` first).
3. Never the same path twice in one tick; never more than the budget.

A probe result is ground truth at probe time:

- **Exists:** the endpoint is recorded with observe semantics (§3),
  including its link hints joining unknown territory. Probing can
  therefore *grow* unknown territory even as it shrinks it — each
  newly charted endpoint may name places beyond it.
- **Does not exist:** any map entry for the path is dropped (phantom
  cleared), the path leaves unknown territory, and it joins the dead
  set.

Every probe increments a probe counter. Probe count is the cost axis
of the whole design: a map that is complete only because it probes
constantly has traded documentation staleness for load on the
territory, and the benchmark reports probes alongside coverage and
accuracy so that trade is visible rather than hidden.

Budgets are also a safety property, not just an efficiency one (§9):
an explorer without a budget is a scanner.

## 6. Staleness and confidence decay

An entry is **stale** at tick `t` when `t - last_seen > stale_after`
(reference default: 50 ticks). Stale entries are reported stalest
first, which is also the explorer's re-probe order after unknown
territory.

**Confidence** is a decaying score in (0, 1]: 1.0 when fresh, halving
every `half_life` ticks of age since `last_seen` (reference default
half-life: 50 ticks, i.e. `confidence = 0.5 ** (age / half_life)`).
Confidence is a statement about evidence age only. It does not know
about churn rate, endpoint criticality, or version history, and a
fresh observation of a soon-to-be-removed endpoint still reads 1.0
until time passes. Consumers should treat confidence as "how long
since we last checked", never as "probability this is correct" —
those coincide only under assumptions this model does not make.

Staleness and confidence are deliberately redundant views of the same
age signal: a boolean for scheduling probes, a curve for display and
ranking. Neither deletes anything. Deletion happens only on a probe
that finds the path gone (§5); age alone never proves absence.

## 7. Coverage, accuracy, and phantoms

Let *correctly mapped* mean: the path exists in the territory **and**
the map's recorded version equals the territory's current version. A
mapped path at the wrong version is not correct; it is a confident
lie of a different shape than a phantom.

- **Coverage** = correctly mapped / size of territory. "Of what
  exists, how much do we have right?" Coverage is 0.0 when the
  territory is empty (nothing to cover, defined as 0 rather than
  vacuously perfect, so empty-territory runs do not flatter the map).
- **Accuracy** = correctly mapped / size of map. "Of what we claim,
  how much is right?" Accuracy is 1.0 when the map is empty —
  vacuously, since an empty map makes no false claims. This asymmetry
  is intentional and must be read alongside coverage: an empty map is
  perfectly accurate and perfectly useless.
- **Phantoms** = mapped paths that no longer exist. Counted separately
  because they are the failure mode static docs cannot self-detect at
  all, and the living map detects only by probing.

Static docs are scored with exactly the same definitions against the
current territory, from their frozen snapshot. At zero churn the
baseline is expected to be hard to beat — it starts complete and
nothing invalidates it — and any honest report of results must show
that case rather than hide it. The living map's claim is narrower:
*under churn*, evidence plus budgeted probing should degrade more
gracefully than a snapshot, at a measurable probe cost. Whether, and
by how much, is for generated benchmark results to say, not this
document.

## 8. Churn and the simulation model

The reference simulation is deterministic: one seeded PRNG
(`random.Random(seed)`), no wall-clock, no hash-order dependence.
Same seed, same run, byte-identical summary.

- **Territory:** paths `/r0` … `/r{n-1}` (default n=60), each linking
  to two others, deterministically.
- **Traffic:** `traffic_per_tick` observations per tick (default 20),
  drawn with Zipf-like weights `1/(rank+1)` over current endpoints.
  Popular endpoints dominate; the tail is rarely seen.
- **Churn:** each tick, three independent rolls, each with probability
  `churn` (default 0.02): add a new endpoint (fresh path, links into
  the existing territory), remove a random endpoint, change a random
  endpoint's version (bump version, keep links). Empty-territory
  guards apply. Add/remove/change are independent, so a tick can do
  several or none.
- **Order per tick:** churn first, then traffic, then explorer probes
  resolved against territory truth. Static docs are frozen before
  tick 0.
- **Reporting:** a summary (coverage, accuracy, phantom/stale/unknown/
  mapped counts, probes, for both maps) plus a time series every 10
  ticks including the final tick. Floats rounded to 4 decimal places.

The model is a caricature, and its simplifications are listed in §11.
In particular, churn here is uniform-random; real APIs change in
correlated, announced, versioned ways that a real cartographer could
exploit and this one cannot.

## 9. Abuse considerations

A map drawn from traffic and hints inherits the trustworthiness of
both. The following are in-scope threats for any real deployment of
this idea, and mostly out of scope for the simulation, which models
none of them — that gap is stated plainly so nobody mistakes the
simulation for a security analysis.

- **Poisoned links.** A malicious or compromised endpoint can link to
  arbitrary paths, flooding unknown territory and steering the
  explorer's budget wherever the attacker wants — including at
  internal-only or expensive endpoints. Mitigations a real system
  needs: link hints accepted only from trusted sources, per-source
  unknown-territory quotas, allow-listed path shapes, and never
  probing a hinted path with credentials it was not hinted under.
- **Probe amplification / SSRF-shaped risk.** An explorer that probes
  whatever links tell it to is a server-side request forgery primitive
  wearing a cartographer's hat. The budget (§5) bounds rate, not
  target selection. Real deployments must constrain probe targets to
  the API's own origin and path space, use safe methods only (GET),
  refuse redirects off-origin, and treat hinted URLs as untrusted
  input — because they are.
- **Traffic spoofing.** If observation feeds the map, forged traffic
  forges the map: fake observations can confirm phantoms, resurrect
  dead paths, and poison version records. Observation should come
  from the server's own request log or gateway, not from
  client-supplied telemetry, and a single observation source should
  not be able to outweigh probe evidence.
- **Explorer as scanner.** Budgeted, sorted, deterministic probing of
  unknown paths is indistinguishable from enumeration to the
  territory's defenders — because it is enumeration, with permission.
  It needs an identifiable user agent, published probe policy,
  rate limits honoured from the territory side (429 / Retry-After),
  and an opt-out. Probing someone else's API this way without consent
  is scanning, whatever the map is called.
- **Version probing as fingerprinting.** Recording exact versions of
  every endpoint, including unadvertised ones found via hints, is
  precisely the inventory an attacker wants. The map itself becomes a
  sensitive asset (§10).

## 10. Privacy considerations

- **Traffic metadata is behaviour.** Which endpoints are observed, how
  often, and in what order reveals what clients do — including, in
  aggregate, things no single request reveals. A cartographer should
  record endpoint identity and version, not payloads, not client
  identity, and should aggregate counts rather than retain per-request
  records. The reference model keeps only per-entry counts and
  first/last seen ticks, deliberately.
- **Unknown territory leaks intent.** Link hints may name endpoints
  that exist but are unlisted (admin, beta, partner-only). Charting
  them into a shared map publishes their existence. Maps need the
  same access control as the most sensitive endpoint they name.
- **Dead and phantom lists leak history.** What used to exist, and
  when it vanished, is also information. Retention of dead entries
  (§4) should be time-bounded in real deployments even though the
  reference model keeps them for the run.

## 11. Honest limits

- This is a simulation of an idea, not a discovery protocol. Nothing
  here negotiates, authenticates, or interoperates.
- The Zipf tail may never be observed and, if it is also never linked,
  never becomes unknown territory either: **the map cannot chart what
  nothing references.** Completeness is bounded by link connectivity.
- Phantoms persist between removal and the next probe of that path.
  With budget 0 they persist forever; the no-explorer map's accuracy
  can only decay under removal churn.
- Dead entries never expire in the reference model, so a resurrected
  path is invisible to hints until traffic observes it (§4).
- Confidence is evidence age, not correctness probability (§6).
- Churn is uniform and memoryless; real change is bursty, correlated,
  and often announced. Results under this churn model do not transfer
  quantitatively to any real API.
- Probing is modelled as free of side effects and always truthful.
  Real probes can be rate-limited, redirected, personalised,
  A/B-tested, or lied to.
- Static docs win when nothing changes, and cost zero probes always.
  The living map must justify its probe budget under churn or not at
  all; that justification is empirical and belongs to generated
  results, not to this specification.

## 12. References

- `CONTRACT.md` in this repository — the binding build contract,
  including the exact core API this specification describes.
- `bench/bench.py` — scenario runner over the simulation; generates
  `bench/results.json` at integration time. No numbers are quoted in
  this document because none are known until that run.
