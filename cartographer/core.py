"""Cartographer Protocol core: APIs map themselves.

Live traffic draws the map (observed endpoints), link hints in responses
mark unknown territory, budgeted explorers probe uncharted/stale
endpoints, and entries go stale when the territory changes underneath
the map. The baseline is static docs frozen at t=0.

Python stdlib only. ``simulate`` is fully deterministic for a given seed:
it uses ``random.Random(seed)`` and sorted orderings everywhere, never
wall-clock time or hash ordering.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Endpoint:
    """One endpoint in the territory (ground truth) or seen in traffic."""

    path: str
    method: str = "GET"
    version: int = 1
    links: tuple[str, ...] = ()


class Territory:
    """Ground truth: the endpoints that actually exist right now."""

    def __init__(self, endpoints=()):
        self.endpoints: dict[str, Endpoint] = {}
        for ep in endpoints:
            self.add(ep)

    def add(self, ep: Endpoint) -> None:
        self.endpoints[ep.path] = ep

    def remove(self, path: str) -> bool:
        """Remove ``path``; return True if it existed."""
        return self.endpoints.pop(path, None) is not None

    def change(self, path: str) -> Endpoint:
        """Bump ``path``'s version (keeping method and links).

        Raises KeyError if the path does not exist.
        """
        old = self.endpoints[path]
        new = replace(old, version=old.version + 1)
        self.endpoints[path] = new
        return new

    def paths(self) -> list[str]:
        return sorted(self.endpoints)

    def __len__(self) -> int:
        return len(self.endpoints)

    def __contains__(self, path: str) -> bool:
        return path in self.endpoints


@dataclass
class MapEntry:
    """What the map believes about one endpoint."""

    path: str
    version: int
    first_seen: int
    last_seen: int
    count: int = 1
    confirmed: bool = True

    def confidence(self, tick: int, half_life: float = 50) -> float:
        """1.0 when fresh, halving every ``half_life`` ticks of age.

        Age is measured since ``last_seen``; a tick at or before
        ``last_seen`` is fully fresh.
        """
        age = tick - self.last_seen
        if age <= 0:
            return 1.0
        if half_life <= 0:
            return 0.0
        return 0.5 ** (age / half_life)


class ApiMap:
    """A map drawn from observations and explorer probes."""

    def __init__(self, stale_after: int = 50):
        self.stale_after = stale_after
        self.entries: dict[str, MapEntry] = {}
        self.unknown: set[str] = set()  # hinted by links, not yet mapped
        self.dead: set[str] = set()  # probed, not there
        self.probes: int = 0

    def observe(self, ep: Endpoint, tick: int) -> None:
        """Record seeing ``ep`` at ``tick`` (traffic or a probe hit)."""
        entry = self.entries.get(ep.path)
        if entry is None:
            self.entries[ep.path] = MapEntry(
                path=ep.path,
                version=ep.version,
                first_seen=tick,
                last_seen=tick,
                count=1,
                confirmed=True,
            )
        else:
            entry.version = ep.version
            entry.last_seen = tick
            entry.count += 1
            entry.confirmed = True
        self.unknown.discard(ep.path)
        self.dead.discard(ep.path)
        for target in ep.links:
            if target not in self.entries and target not in self.dead:
                self.unknown.add(target)

    def probe_result(self, path: str, ep_or_none, tick: int) -> None:
        """Record an explorer probe of ``path`` against ground truth."""
        self.probes += 1
        if ep_or_none is not None:
            self.observe(ep_or_none, tick)
        else:
            # Phantom cleared: whatever we believed, it is not there.
            self.entries.pop(path, None)
            self.unknown.discard(path)
            self.dead.add(path)

    def _correct(self, territory: Territory) -> int:
        return sum(
            1
            for path, entry in self.entries.items()
            if path in territory
            and territory.endpoints[path].version == entry.version
        )

    def coverage(self, territory: Territory) -> float:
        """Correctly-mapped / existing endpoints; 0.0 if none exist."""
        if len(territory) == 0:
            return 0.0
        return self._correct(territory) / len(territory)

    def accuracy(self, territory: Territory) -> float:
        """Correctly-mapped / mapped entries.

        1.0 when nothing is mapped (vacuously accurate: the map makes
        no false claims), even though coverage is then 0.
        """
        if not self.entries:
            return 1.0
        return self._correct(territory) / len(self.entries)

    def phantom(self, territory: Territory) -> list[str]:
        """Mapped paths that no longer exist, sorted."""
        return sorted(p for p in self.entries if p not in territory)

    def stale(self, tick: int) -> list[str]:
        """Mapped paths not seen for over ``stale_after`` ticks.

        Stalest first; ties break by path for determinism.
        """
        stale_entries = [
            e for e in self.entries.values() if tick - e.last_seen > self.stale_after
        ]
        stale_entries.sort(key=lambda e: (e.last_seen, e.path))
        return [e.path for e in stale_entries]

    def snapshot(self, tick: int) -> dict:
        """JSON-able view of the map at ``tick``."""
        return {
            "entries": [
                {
                    "path": e.path,
                    "version": e.version,
                    "first_seen": e.first_seen,
                    "last_seen": e.last_seen,
                    "count": e.count,
                    "confirmed": e.confirmed,
                    "confidence": round(e.confidence(tick), 4),
                }
                for e in sorted(self.entries.values(), key=lambda e: e.path)
            ],
            "unknown": sorted(self.unknown),
            "dead": sorted(self.dead),
            "probes": self.probes,
        }


class Explorer:
    """Budgeted prober: unknown territory first, then the stalest."""

    def __init__(self, budget: int = 2):
        self.budget = budget

    def choose(self, api_map: ApiMap, tick: int) -> list[str]:
        """At most ``budget`` paths to probe; never duplicates.

        Unknown territory first (sorted, for determinism), then stale
        mapped entries stalest-first. Fresh mapped entries are not
        probed: there is nothing to learn from them yet.
        """
        if self.budget <= 0:
            return []
        chosen: list[str] = []
        seen: set[str] = set()
        for path in sorted(api_map.unknown):
            if len(chosen) >= self.budget:
                break
            if path not in seen:
                chosen.append(path)
                seen.add(path)
        for path in api_map.stale(tick):
            if len(chosen) >= self.budget:
                break
            if path not in seen:
                chosen.append(path)
                seen.add(path)
        return chosen


class StaticDocs:
    """Baseline: path -> version frozen at construction, never updated."""

    def __init__(self, territory: Territory):
        self.versions: dict[str, int] = {
            path: territory.endpoints[path].version for path in territory.paths()
        }

    def __len__(self) -> int:
        return len(self.versions)

    def _correct(self, territory: Territory) -> int:
        return sum(
            1
            for path, version in self.versions.items()
            if path in territory
            and territory.endpoints[path].version == version
        )

    def coverage(self, territory: Territory) -> float:
        """Correctly-documented / existing endpoints; 0.0 if none exist."""
        if len(territory) == 0:
            return 0.0
        return self._correct(territory) / len(territory)

    def accuracy(self, territory: Territory) -> float:
        """Correctly-documented / documented; 1.0 if nothing documented."""
        if not self.versions:
            return 1.0
        return self._correct(territory) / len(self.versions)

    def phantom(self, territory: Territory) -> list[str]:
        """Documented paths that no longer exist, sorted."""
        return sorted(p for p in self.versions if p not in territory)


def _initial_links(index: int, n: int) -> tuple[str, ...]:
    """Two deterministic link targets for ``/r{index}`` out of ``n``."""
    links: list[str] = []
    for offset in (1, 7, 2, 3, 5, 11):
        if len(links) >= 2:
            break
        target = (index + offset) % n
        path = f"/r{target}"
        if target != index and path not in links:
            links.append(path)
    return tuple(links)


def simulate(
    seed: int = 42,
    ticks: int = 200,
    n_endpoints: int = 60,
    churn: float = 0.02,
    explorer_budget: int = 2,
    traffic_per_tick: int = 20,
    stale_after: int = 50,
) -> dict:
    """Run the cartographer against static docs under churn.

    Deterministic: ``random.Random(seed)`` is the only randomness and
    every iteration over paths is sorted. Per tick, in order: churn
    (independent add / remove / change rolls, each with probability
    ``churn``), Zipf-like traffic (weights ``1/(rank+1)`` over current
    endpoints in sorted-path rank order), then explorer probes answered
    from territory truth. StaticDocs is frozen before tick 0.
    """
    rng = random.Random(seed)
    territory = Territory(
        Endpoint(path=f"/r{i}", links=_initial_links(i, n_endpoints))
        for i in range(n_endpoints)
    )
    static = StaticDocs(territory)
    api_map = ApiMap(stale_after=stale_after)
    explorer = Explorer(budget=explorer_budget)
    next_id = n_endpoints
    series: list[dict] = []

    for tick in range(ticks):
        # --- churn: independent rolls per event type ---
        if rng.random() < churn:
            existing = territory.paths()
            if existing:
                k = min(2, len(existing))
                links = tuple(rng.sample(existing, k))
            else:
                links = ()
            territory.add(Endpoint(path=f"/r{next_id}", links=links))
            next_id += 1
        if rng.random() < churn and len(territory) > 0:
            territory.remove(rng.choice(territory.paths()))
        if rng.random() < churn and len(territory) > 0:
            territory.change(rng.choice(territory.paths()))

        # --- traffic: Zipf-like over current endpoints ---
        paths = territory.paths()
        if paths and traffic_per_tick > 0:
            weights = [1.0 / (rank + 1) for rank in range(len(paths))]
            for path in rng.choices(paths, weights=weights, k=traffic_per_tick):
                api_map.observe(territory.endpoints[path], tick)

        # --- explorer probes against ground truth ---
        for path in explorer.choose(api_map, tick):
            api_map.probe_result(path, territory.endpoints.get(path), tick)

        if (tick + 1) % 10 == 0 or tick == ticks - 1:
            series.append(
                {
                    "tick": tick,
                    "coverage": round(api_map.coverage(territory), 4),
                    "accuracy": round(api_map.accuracy(territory), 4),
                    "static_coverage": round(static.coverage(territory), 4),
                    "static_accuracy": round(static.accuracy(territory), 4),
                }
            )

    final_tick = ticks - 1 if ticks > 0 else 0
    return {
        "params": {
            "seed": seed,
            "ticks": ticks,
            "n_endpoints": n_endpoints,
            "churn": churn,
            "explorer_budget": explorer_budget,
            "traffic_per_tick": traffic_per_tick,
            "stale_after": stale_after,
        },
        "cartographer": {
            "coverage": round(api_map.coverage(territory), 4),
            "accuracy": round(api_map.accuracy(territory), 4),
            "phantom": len(api_map.phantom(territory)),
            "stale": len(api_map.stale(final_tick)),
            "unknown": len(api_map.unknown),
            "mapped": len(api_map.entries),
            "probes": api_map.probes,
        },
        "static": {
            "coverage": round(static.coverage(territory), 4),
            "accuracy": round(static.accuracy(territory), 4),
            "phantom": len(static.phantom(territory)),
            "mapped": len(static),
        },
        "series": series,
    }
