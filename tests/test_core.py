import json
import unittest

from cartographer import (
    ApiMap,
    Endpoint,
    Explorer,
    MapEntry,
    StaticDocs,
    Territory,
    simulate,
)


class TestTerritory(unittest.TestCase):
    def test_add_remove_change_contains_len_paths(self):
        t = Territory([Endpoint("/b", links=("/a",)), Endpoint("/a")])
        self.assertEqual(t.paths(), ["/a", "/b"])
        self.assertEqual(len(t), 2)
        self.assertIn("/a", t)
        changed = t.change("/b")
        self.assertEqual(changed.version, 2)
        self.assertEqual(changed.links, ("/a",))  # links kept
        self.assertEqual(t.endpoints["/b"].version, 2)
        self.assertTrue(t.remove("/a"))
        self.assertFalse(t.remove("/a"))
        self.assertNotIn("/a", t)

    def test_change_missing_raises(self):
        with self.assertRaises(KeyError):
            Territory().change("/nope")

    def test_endpoint_defaults_and_frozen(self):
        ep = Endpoint("/x")
        self.assertEqual((ep.method, ep.version, ep.links), ("GET", 1, ()))
        with self.assertRaises(Exception):
            ep.version = 2


class TestObserve(unittest.TestCase):
    def test_observe_creates_entry_and_marks_unknown_links(self):
        m = ApiMap()
        m.observe(Endpoint("/a", version=3, links=("/b", "/c")), tick=5)
        entry = m.entries["/a"]
        self.assertEqual(
            (entry.version, entry.first_seen, entry.last_seen, entry.count),
            (3, 5, 5, 1),
        )
        self.assertTrue(entry.confirmed)
        self.assertEqual(m.unknown, {"/b", "/c"})

    def test_observe_updates_and_clears_unknown_and_dead(self):
        m = ApiMap()
        m.observe(Endpoint("/a", links=("/b",)), tick=0)
        m.probe_result("/b", None, tick=1)  # /b probed dead
        self.assertEqual(m.dead, {"/b"})
        # A later link hint to a dead path does not resurrect it as unknown.
        m.observe(Endpoint("/a", version=2, links=("/b", "/d")), tick=2)
        self.assertEqual(m.unknown, {"/d"})
        self.assertEqual(m.entries["/a"].version, 2)
        self.assertEqual(m.entries["/a"].count, 2)
        self.assertEqual(m.entries["/a"].first_seen, 0)
        self.assertEqual(m.entries["/a"].last_seen, 2)
        # Actually seeing /b clears it from dead.
        m.observe(Endpoint("/b"), tick=3)
        self.assertEqual(m.dead, set())
        self.assertIn("/b", m.entries)

    def test_observe_mapped_link_target_not_unknown(self):
        m = ApiMap()
        m.observe(Endpoint("/b"), tick=0)
        m.observe(Endpoint("/a", links=("/b", "/a")), tick=1)
        self.assertEqual(m.unknown, set())


class TestProbeResult(unittest.TestCase):
    def test_probe_dead_clears_phantom(self):
        t = Territory([Endpoint("/a")])
        m = ApiMap()
        m.observe(Endpoint("/a"), tick=0)
        m.observe(Endpoint("/gone", links=("/a",)), tick=0)
        self.assertEqual(m.phantom(t), ["/gone"])
        m.probe_result("/gone", None, tick=10)
        self.assertEqual(m.probes, 1)
        self.assertEqual(m.phantom(t), [])
        self.assertNotIn("/gone", m.entries)
        self.assertEqual(m.dead, {"/gone"})

    def test_probe_hit_observes(self):
        m = ApiMap()
        m.observe(Endpoint("/a", links=("/b",)), tick=0)
        m.probe_result("/b", Endpoint("/b", version=4, links=("/c",)), tick=1)
        self.assertEqual(m.probes, 1)
        self.assertEqual(m.entries["/b"].version, 4)
        self.assertEqual(m.unknown, {"/c"})


class TestCoverageAccuracy(unittest.TestCase):
    def test_edge_cases_empty(self):
        empty = Territory()
        m = ApiMap()
        self.assertEqual(m.coverage(empty), 0.0)
        self.assertEqual(m.accuracy(empty), 1.0)  # vacuous: no false claims
        docs = StaticDocs(empty)
        self.assertEqual(docs.coverage(empty), 0.0)
        self.assertEqual(docs.accuracy(empty), 1.0)
        self.assertEqual(docs.phantom(empty), [])

    def test_version_mismatch_counts_against_both(self):
        t = Territory([Endpoint("/a", version=2), Endpoint("/b")])
        m = ApiMap()
        m.observe(Endpoint("/a", version=1), tick=0)  # stale version
        m.observe(Endpoint("/b"), tick=0)
        m.observe(Endpoint("/phantom"), tick=0)
        self.assertAlmostEqual(m.coverage(t), 0.5)  # only /b correct of 2
        self.assertAlmostEqual(m.accuracy(t), 1 / 3)  # only /b correct of 3
        self.assertEqual(m.phantom(t), ["/phantom"])


class TestStaleAndConfidence(unittest.TestCase):
    def test_stale_order_stalest_first(self):
        m = ApiMap(stale_after=10)
        m.observe(Endpoint("/new"), tick=95)
        m.observe(Endpoint("/mid"), tick=50)
        m.observe(Endpoint("/old"), tick=10)
        m.observe(Endpoint("/older"), tick=10)
        # tick 100: /new is 5 old (fresh); boundary tick-last_seen == 10
        # is not stale (strictly greater required).
        self.assertEqual(m.stale(100), ["/old", "/older", "/mid"])
        m2 = ApiMap(stale_after=10)
        m2.observe(Endpoint("/edge"), tick=90)
        self.assertEqual(m2.stale(100), [])
        self.assertEqual(m2.stale(101), ["/edge"])

    def test_confidence_decay(self):
        e = MapEntry(path="/a", version=1, first_seen=0, last_seen=100)
        self.assertEqual(e.confidence(100), 1.0)
        self.assertEqual(e.confidence(90), 1.0)  # before last_seen: fresh
        self.assertAlmostEqual(e.confidence(150), 0.5)  # one half-life
        self.assertAlmostEqual(e.confidence(200), 0.25)
        self.assertAlmostEqual(e.confidence(110, half_life=10), 0.5)
        self.assertLess(e.confidence(300), e.confidence(200))


class TestExplorer(unittest.TestCase):
    def _map(self):
        m = ApiMap(stale_after=10)
        m.observe(Endpoint("/hub", links=("/u2", "/u1", "/u3")), tick=0)
        m.observe(Endpoint("/stale"), tick=0)
        m.observe(Endpoint("/fresh"), tick=99)
        return m

    def test_unknown_first_sorted_then_stalest(self):
        m = self._map()
        # /hub and /stale both stale at tick 100 (last_seen 0).
        self.assertEqual(
            Explorer(budget=5).choose(m, tick=100),
            ["/u1", "/u2", "/u3", "/hub", "/stale"],
        )

    def test_budget_caps_and_zero(self):
        m = self._map()
        self.assertEqual(Explorer(budget=2).choose(m, tick=100), ["/u1", "/u2"])
        self.assertEqual(Explorer(budget=0).choose(m, tick=100), [])

    def test_no_duplicates_and_fresh_not_probed(self):
        m = ApiMap(stale_after=10)
        m.observe(Endpoint("/fresh", links=("/fresh",)), tick=99)
        self.assertEqual(Explorer(budget=3).choose(m, tick=100), [])


class TestStaticDocs(unittest.TestCase):
    def test_decay_under_manual_churn(self):
        t = Territory([Endpoint("/a"), Endpoint("/b"), Endpoint("/c")])
        docs = StaticDocs(t)
        self.assertEqual(docs.coverage(t), 1.0)
        self.assertEqual(docs.accuracy(t), 1.0)
        t.change("/a")  # version drifts
        t.remove("/b")  # phantom
        t.add(Endpoint("/d"))  # undocumented
        self.assertAlmostEqual(docs.coverage(t), 1 / 3)  # only /c of a,c,d
        self.assertAlmostEqual(docs.accuracy(t), 1 / 3)  # only /c of a,b,c
        self.assertEqual(docs.phantom(t), ["/b"])
        # Frozen: later territory changes do not leak into the docs.
        t.change("/c")
        self.assertEqual(docs.versions["/c"], 1)


class TestSnapshot(unittest.TestCase):
    def test_snapshot_shape_and_json(self):
        m = ApiMap()
        m.observe(Endpoint("/b", links=("/u",)), tick=0)
        m.observe(Endpoint("/a"), tick=10)
        m.probe_result("/dead", None, tick=10)
        snap = m.snapshot(tick=10)
        json.dumps(snap)  # must be JSON-able
        self.assertEqual([e["path"] for e in snap["entries"]], ["/a", "/b"])
        self.assertEqual(snap["unknown"], ["/u"])
        self.assertEqual(snap["dead"], ["/dead"])
        self.assertEqual(snap["probes"], 1)
        by_path = {e["path"]: e for e in snap["entries"]}
        self.assertEqual(by_path["/a"]["confidence"], 1.0)
        self.assertLess(by_path["/b"]["confidence"], 1.0)


class TestSimulate(unittest.TestCase):
    def test_determinism_and_json(self):
        a = simulate(seed=7, ticks=120, churn=0.05)
        b = simulate(seed=7, ticks=120, churn=0.05)
        self.assertEqual(a, b)
        json.dumps(a)
        self.assertNotEqual(a, simulate(seed=8, ticks=120, churn=0.05))

    def test_shape_params_series(self):
        r = simulate(seed=42, ticks=200)
        self.assertEqual(
            r["params"],
            {
                "seed": 42,
                "ticks": 200,
                "n_endpoints": 60,
                "churn": 0.02,
                "explorer_budget": 2,
                "traffic_per_tick": 20,
                "stale_after": 50,
            },
        )
        self.assertEqual(
            set(r["cartographer"]),
            {"coverage", "accuracy", "phantom", "stale", "unknown",
             "mapped", "probes"},
        )
        self.assertEqual(
            set(r["static"]), {"coverage", "accuracy", "phantom", "mapped"}
        )
        self.assertEqual(len(r["series"]), 20)
        self.assertEqual(r["series"][-1]["tick"], 199)  # final tick included
        for row in r["series"]:
            self.assertEqual(
                set(row),
                {"tick", "coverage", "accuracy",
                 "static_coverage", "static_accuracy"},
            )
            for key in ("coverage", "accuracy",
                        "static_coverage", "static_accuracy"):
                self.assertTrue(0.0 <= row[key] <= 1.0)

    def test_series_includes_final_for_uneven_ticks(self):
        r = simulate(ticks=25)
        self.assertEqual([row["tick"] for row in r["series"]], [9, 19, 24])

    def test_no_churn_static_docs_stay_perfect(self):
        r = simulate(churn=0.0)
        self.assertEqual(r["static"]["coverage"], 1.0)
        self.assertEqual(r["static"]["accuracy"], 1.0)
        self.assertEqual(r["static"]["phantom"], 0)

    def test_cartographer_beats_static_under_churn(self):
        r = simulate(seed=42, churn=0.08)
        self.assertGreater(
            r["cartographer"]["coverage"], r["static"]["coverage"]
        )

    def test_explorer_beats_no_explorer_under_churn_sparse_traffic(self):
        # Verified empirically before asserting: at the default
        # traffic_per_tick=20 over 200 ticks, traffic alone saturates
        # coverage and the explorer adds ~nothing to final coverage.
        # Where traffic is sparse, link-hint exploration is decisive:
        # across seeds 1..5 here the explorer wins every seed by a wide
        # margin (avg coverage ~0.96 vs ~0.75 at these parameters).
        for seed in range(1, 6):
            with_explorer = simulate(
                seed=seed, ticks=100, churn=0.02,
                explorer_budget=2, traffic_per_tick=2,
            )
            without = simulate(
                seed=seed, ticks=100, churn=0.02,
                explorer_budget=0, traffic_per_tick=2,
            )
            self.assertGreater(
                with_explorer["cartographer"]["coverage"],
                without["cartographer"]["coverage"],
                f"seed {seed}",
            )
            self.assertGreater(with_explorer["cartographer"]["probes"], 0)
            self.assertEqual(without["cartographer"]["probes"], 0)

    def test_explorer_reaches_coverage_faster_at_defaults(self):
        # Honest companion claim at default traffic: the explorer's edge
        # is speed of discovery (early series), not final coverage.
        with_explorer = simulate(seed=42, explorer_budget=2)
        without = simulate(seed=42, explorer_budget=0)
        self.assertGreater(
            with_explorer["series"][0]["coverage"],
            without["series"][0]["coverage"],
        )


if __name__ == "__main__":
    unittest.main()
