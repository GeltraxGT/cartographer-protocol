#!/usr/bin/env python3
"""Benchmark for the Cartographer Protocol simulation.

Scenarios: churn in {0.0, 0.02, 0.08} x explorer_budget in {0, 2},
seeds [1, 2, 3, 4, 5] averaged, ticks=200. For each scenario we report
mean coverage / accuracy / phantom / probes for the cartographer map
and mean coverage / accuracy / phantom for static docs (static docs
never probe, so their probe count is 0 by construction).

If the core (cartographer.core) is absent, this refuses cleanly:
message to stderr, exit 1. It never fabricates results.

Run directly:  python3 bench/bench.py
Writes bench/results.json (sorted keys, indent 2) and prints a table.
results.json is generated at integration against the merged core and
is not committed in the slice that introduced this file.
"""

import json
import os
import statistics
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

CHURNS = (0.0, 0.02, 0.08)
EXPLORER_BUDGETS = (0, 2)
SEEDS = (1, 2, 3, 4, 5)
TICKS = 200


def _load_simulate():
    try:
        from cartographer.core import simulate
    except Exception as exc:  # core absent or broken: refuse, don't invent
        raise RuntimeError(
            "cartographer core is not available (%s: %s); "
            "refusing to fabricate benchmark results" % (type(exc).__name__, exc)
        ) from exc
    return simulate


def _mean(values):
    return round(statistics.fmean(values), 4)


def run():
    """Run all scenarios; return a JSON-able dict of averaged results."""
    simulate = _load_simulate()
    scenarios = []
    for churn in CHURNS:
        for budget in EXPLORER_BUDGETS:
            runs = [
                simulate(seed=seed, ticks=TICKS, churn=churn,
                         explorer_budget=budget)
                for seed in SEEDS
            ]
            scenarios.append({
                "churn": churn,
                "explorer_budget": budget,
                "seeds": list(SEEDS),
                "ticks": TICKS,
                "cartographer": {
                    "coverage": _mean([r["cartographer"]["coverage"] for r in runs]),
                    "accuracy": _mean([r["cartographer"]["accuracy"] for r in runs]),
                    "phantom": _mean([r["cartographer"]["phantom"] for r in runs]),
                    "probes": _mean([r["cartographer"]["probes"] for r in runs]),
                },
                "static": {
                    "coverage": _mean([r["static"]["coverage"] for r in runs]),
                    "accuracy": _mean([r["static"]["accuracy"] for r in runs]),
                    "phantom": _mean([r["static"]["phantom"] for r in runs]),
                    "probes": 0,
                },
            })
    return {
        "ticks": TICKS,
        "seeds": list(SEEDS),
        "scenarios": scenarios,
    }


def _print_table(results):
    header = (
        "%-8s %-8s | %-28s | %-28s"
        % ("churn", "budget", "cartographer cov/acc/ph/probes",
           "static cov/acc/ph/probes")
    )
    print(header)
    print("-" * len(header))
    for s in results["scenarios"]:
        c, st = s["cartographer"], s["static"]
        print(
            "%-8s %-8s | %.4f / %.4f / %-6s / %-6s | %.4f / %.4f / %-6s / %-6s"
            % (s["churn"], s["explorer_budget"],
               c["coverage"], c["accuracy"], c["phantom"], c["probes"],
               st["coverage"], st["accuracy"], st["phantom"], st["probes"])
        )


def main(argv=None):
    try:
        results = run()
    except RuntimeError as exc:
        print("bench: %s" % exc, file=sys.stderr)
        return 1
    out_path = os.path.join(REPO_ROOT, "bench", "results.json")
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(results, fh, sort_keys=True, indent=2)
        fh.write("\n")
    _print_table(results)
    print("wrote %s" % out_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
