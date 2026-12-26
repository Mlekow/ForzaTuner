"""Synthetic recorder → A/A → guided A/B/A → track report, using a temporary database."""

import asyncio
import json
import struct
import unittest
from unittest.mock import patch

from src.api import track
from src.db import aa, baselines
from src.tuning.replay import open_replay
from tests import test_guided_api as p3
from tests import test_validation_api as p2
from tests.test_laps import closed_packet

LAP = {"lap": 0, "confirmed": True}
RANGE = {"first": 0, "last": 1, "confirmed": True}


class TrackAPI(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = p2.ValidationAPI.asyncSetUp
    post = p2.ValidationAPI.post
    stop = p2.ValidationAPI.stop

    def feed(self, origin, variant, duration, timed):
        for t in range(origin - 100, origin + duration + 100, 25):
            case = "b" if variant in ("two", "lift") else variant
            packet = bytearray(closed_packet(t, case, start_ms=origin, duration_ms=duration))
            if not timed:
                struct.pack_into("<H", packet, 312, 0)
            if variant == "two" and 10800 <= t - origin < 11250:
                struct.pack_into("<2f", packet, 172, 0.5, 0.5)
            if variant == "lift" and 12600 <= t - origin < 13300:
                packet[315] = 0
            self.raw.receive(bytes(packet))
            self.raw.mark_run(f"{origin:032x}")

    async def reference(self):
        self.rid = self.raw.start(profile="default")["id"]
        self.base = f"{p2.ROOT}/{self.rid}"

        def capture():
            for t in range(14900, 195100, 25):
                self.raw.receive(closed_packet(t))
                self.raw.mark_run("a" * 32)

        await asyncio.to_thread(capture)
        self.assertEqual(self.raw.stop()["dropped"], 0)

    async def trial(self, variant="b", delta=-250, origin=20, timed=True, **changes):
        plan = {**p2.PLAN, **changes}
        self.key = (await self.post(self.base + "/aba/start", plan))["id"]
        self.url = f"{p2.ROOT}/{self.key}/aba"
        for i in range(9):
            b = i % 3 == 1
            if i:
                await self.post(
                    self.url + "/next", {"expected": i, "value": plan["after"] if b else plan["before"]}
                )
            await asyncio.to_thread(
                self.feed,
                (origin + 2 * i) * 15000,
                variant if b else "a",
                15000 + (delta if b else 0),
                timed,
            )
        await self.stop()
        report = await self.post(self.url, {"confirmed": True})
        self.assertEqual(
            report["decision"], "keep_b", str(report["blockers"]) + str(report["groups"])[:600]
        )

    async def report(self):
        report = await self.post(self.base + "/track", LAP)
        self.assertTrue(report["plans"], str(report["issues"]))
        return report["plans"][0]

    async def test_old_untimed_off_target_warning_survives_new_faster_laps(self):
        await self.reference()
        await self.trial("remote_cost", timed=False)
        partial = await self.report()
        self.assertEqual(partial["costs"], [2])
        self.assertEqual(partial["unknown"], [2])
        self.assertEqual(partial["lap"]["n"], 0)
        await self.trial(origin=40)
        p = await self.report()
        self.assertEqual(p["costs"], [2])
        self.assertEqual(p["action"], "restore")
        self.assertEqual(p["lap"]["n"], 3)
        self.assertEqual(p["lap"]["status"], "faster")

    async def test_full_course(self):
        await self.reference()
        opts = await self.post(self.base + "/track/options", {})
        self.assertEqual(len(opts["laps"]), 12)
        self.assertTrue(opts["integrity"])
        self.assertEqual(opts["laps"][0]["indices"], [0, 1])
        self.assertEqual((await self.post(self.base + "/track", LAP))["plans"], [])
        await self.trial()
        p = await self.report()
        self.assertEqual(p["action"], "confirm", str(p["lap"])[:1100])
        self.assertEqual(p["lap"]["time_ms"]["median"], -250)
        self.assertEqual(p["lap"]["n"], 3)

    async def test_marker_inside_lap_and_missing_stage_block_timing(self):
        await self.reference()
        await self.trial()
        trial = open_replay(self.raw, self.key)
        laps = track._laps(trial)
        original = track._laps
        for changed, reason in (
            (laps[:-1], "lap_incomplete"),
            ([{**laps[0], "end_ns": laps[1]["start_ns"]}, *laps[1:]], "marker"),
        ):
            with patch.object(
                track,
                "_laps",
                side_effect=lambda r, changed=changed: changed if r.id == self.key else original(r),
            ):
                p = await self.report()
                self.assertIn(reason, p["lap"]["reasons"])
                self.assertIsNone(p["lap"]["time_ms"])
                self.assertNotEqual(p["action"], "confirm")

    async def test_drift_at_primary_does_not_clear_a_different_warning(self):
        from src.tuning import track_measure as measure

        await self.reference()
        await self.trial("remote_cost")
        monitor = measure._monitor

        def drift(no, controls, tests):
            return None if no == 1 else monitor(no, controls, tests)

        with patch.object(measure, "_monitor", side_effect=drift):
            for request in (RANGE, LAP):
                r = await self.post(self.base + "/track", request)
                self.assertEqual(r["plans"][0]["costs"], [2])
                self.assertEqual(r["plans"][0]["unknown"], [2])
                self.assertIsNone(r["selected"])
                self.assertIsNone(r["plans"][0]["lap"]["time_ms"])

    async def test_cost_away_from_primary(self):
        await self.reference()
        await self.trial("remote_cost")
        p = await self.report()
        self.assertEqual(p["action"], "restore", str(p["lap"])[:1100])
        self.assertEqual(p["costs"], [2])
        self.assertEqual(p["benefits"], [1])
        r = await self.post(self.base + "/track", RANGE)
        self.assertIsNone(r["selected"])
        self.assertEqual(r["plans"][0]["costs"], [2])
        self.assertIsNone(r["plans"][0]["lap"]["time_ms"])

    async def test_distinct_primary_bends_one_exact_change_and_independent_laps(self):
        await self.reference()
        await self.trial("two")
        first = self.key
        await self.trial("two", target=1, origin=40)
        p = await self.report()
        self.assertEqual(p["benefits"], [1, 2])
        self.assertEqual(p["lap"]["n"], 6)
        self.assertEqual([c["status"] for c in p["corners"]], ["gain", "gain"])
        self.assertEqual([c["groups"][0]["n"] for c in p["corners"]], [3, 3])
        await self.post("/api/guided/" + first, {"enabled": False})
        p = await self.report()
        self.assertEqual(p["lap"]["n"], 3)
        self.assertEqual([c["status"] for c in p["corners"]], ["observed_gain", "gain"])
        await self.post("/api/guided/" + self.key, {"enabled": False})
        self.assertEqual((await self.post(self.base + "/track", LAP))["plans"], [])

    async def test_different_doses_separate_and_loss_overrides_primary(self):
        await self.reference()
        await self.trial(delta=250)
        await self.trial(after=28, origin=40)
        r = await self.post(self.base + "/track", LAP)
        self.assertEqual(r["selected"], 0)
        self.assertEqual(
            [(p["setting"]["after"], p["lap"]["status"], p["action"]) for p in r["plans"]],
            [(28, "faster", "confirm"), (29, "slower", "restore")],
        )
        self.assertEqual(r, await self.post(self.base + "/track", LAP))

    async def test_lift_on_straight_blocks_timing_even_if_target_is_clean(self):
        await self.reference()
        await self.trial("lift")
        p = await self.report()
        self.assertIn("controls", p["lap"]["reasons"])
        self.assertEqual(p["lap"]["n"], 0)
        self.assertIsNone(p["lap"]["time_ms"])
        self.assertNotEqual(p["action"], "confirm")

    async def test_observed_visit_exclusion_and_snapshot_consistency(self):
        await self.reference()
        await self.trial()
        trial = open_replay(self.raw, self.key)
        seg, c = trial.bends[3]
        visit = f"{seg}.{seg}.{c['start_ms']}-{seg}.{c['end_ms']}"
        aa.annotate(self.key, visit, {"kind": "uncertain", "disturbed": True})
        p = await self.report()
        self.assertIn("controls", p["lap"]["reasons"])
        self.assertIsNone(p["lap"]["time_ms"])
        self.assertEqual(p["unknown"], [2])
        aa.annotate(self.key, visit, None)
        with patch.object(
            track, "_history", side_effect=[track._history(trial.segments[0].car, "default"), []]
        ):
            await self.post(self.base + "/track", LAP, 409)

    async def test_source_disappears_or_reading_changes_no_lap_claim(self):
        await self.reference()
        await self.trial()
        raw = self.raw.recording_path(self.key)
        path = raw.with_suffix(".fh6raw.json")
        meta = json.loads(path.read_text())
        meta["validation"]["markers"][1]["value"] = 30
        path.write_text(json.dumps(meta))
        p = await self.report()
        self.assertIn("invalid", p["lap"]["reasons"])
        raw.unlink()
        r = await self.post(self.base + "/track", LAP)
        self.assertEqual(r["issues"], [{"id": self.key, "reason": "missing"}])
        self.assertEqual(r["plans"][0]["benefits"], [1])
        self.assertIsNone(r["plans"][0]["lap"]["time_ms"])

    async def test_reject_unverified_context_or_ambiguous_selection(self):
        await self.reference()
        for change in (
            {"first": 0},
            {"lap": 12},
            {"lap": True},
            {"effect": -100},
            {"lap": None},
            {"lap": None, "first": 0, "last": 2},
        ):
            await self.post(self.base + "/track", {**LAP, **change}, 422)
        await self.post(self.base + "/track", {"lap": 0}, 409)
        await self.trial()
        await self.post(f"{p2.ROOT}/{self.key}/track/options", {}, 422)
        baselines.configure("alternate", True)
        self.assertTrue((await self.post(self.base + "/track/options", {}))["profile_mismatch"])
        await self.post(self.base + "/track", LAP, 409)


class Sections(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = p2.ValidationAPI.asyncSetUp
    post = p2.ValidationAPI.post
    feed = p2.ValidationAPI.feed
    baseline = p2.ValidationAPI.baseline
    stop = p2.ValidationAPI.stop
    batch = p3.GuidedAPI.batch

    async def test_legacy_untimed_capture_never_reports_projected_lap_time(self):
        await self.baseline()
        await self.batch()
        self.assertEqual((await self.post(self.base + "/track/options", {}))["laps"], [])
        await self.post(self.base + "/track", LAP, 422)
        r = await self.post(self.base + "/track", RANGE)
        self.assertFalse(r["timed"])
        self.assertIsNone(r["lap"])
        p = r["plans"][0]
        self.assertIsNone(p["lap"]["time_ms"])
        self.assertEqual(p["benefits"], [1])
        self.assertEqual(p["coverage"], 2)
        self.assertEqual(p["action"], "lap")

    async def test_manual_history_is_local_only_and_does_not_fill_an_unseen_corner(self):
        await self.baseline()
        for first in (20, 23, 26):
            item = await p3.GuidedAPI.manual(self, first)
            self.assertTrue(item["observation"]["eligible"])
        r = await self.post(self.base + "/track", RANGE)
        p = r["plans"][0]
        self.assertEqual(p["benefits"], [1])
        self.assertEqual(p["unknown"], [2])
        self.assertEqual((p["action"], p["next_no"]), ("corner", 2))
        self.assertFalse(p["lap"]["batches"])
