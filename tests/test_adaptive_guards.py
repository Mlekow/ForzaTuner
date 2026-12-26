"""Cross-search vetoes on synthetic raw recordings in a temporary local journal."""

import asyncio
import unittest

from tests import test_adaptive_api as p6
from tests import test_combo_api as p5


class HistoricalGuards(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = p6.AdaptiveAPI.asyncSetUp
    post = p6.AdaptiveAPI.post
    reference = p6.AdaptiveAPI.reference
    feed = p6.AdaptiveAPI.feed
    stop = p6.AdaptiveAPI.stop
    propose = p6.AdaptiveAPI.propose
    request = p6.AdaptiveAPI.request
    start = p6.AdaptiveAPI.start
    drive = p6.AdaptiveAPI.drive
    result = p6.AdaptiveAPI.result
    report = p6.AdaptiveAPI.report

    async def factorial_cost(self, settings, adverse):
        """Only one proper subset hurts the second turn. The full setup is faster."""
        plan = await p5.ComboAPI.start(self, settings=settings)
        full = (1 << len(settings)) - 1
        for i, mask in enumerate(plan["schedule"]):
            if i:
                values = [
                    s["after" if mask & (1 << j) else "before"] for j, s in enumerate(plan["settings"])
                ]
                await self.post(self.url + "/next", {"expected": i, "value": values})
            variant = "remote_cost" if mask == adverse else "a"
            duration = 14500 if mask == full else 15000
            await asyncio.to_thread(self.feed, (20 + 2 * i) * 15000, variant, duration, True)
        await self.stop()
        r = await p5.ComboAPI.result(self)
        self.assertEqual(r["state"], "active", r["result"]["reasons"])
        self.assertEqual([a["mask"] for a in r["result"]["arms"] if a["costs"]], [adverse])
        self.assertFalse(r["result"]["costs"])

    async def test_costly_single_from_factorial_cannot_become_the_simpler_candidate(self):
        await self.reference()
        await self.factorial_cost([p5.Y, p5.X], 1)
        plan = (await self.propose())["plan"]
        self.assertEqual(plan["wins"], 0)
        if plan["status"] == "run":
            self.assertNotEqual(plan["candidate"][0], 29)
        else:
            self.assertIsNone(plan["candidate"])

    async def test_costly_pair_from_three_axis_trial_vetoes_an_old_pair_preview(self):
        await self.reference()
        before = await self.propose()
        self.assertEqual(before["plan"]["candidate"], [29, 25])
        await self.factorial_cost([p5.Z, p5.Y, p5.X], 3)
        current = await self.propose()
        self.assertNotEqual(current["plan"]["candidate"], [29, 25])
        self.assertEqual(current["plan"]["spent"], 0)
        await self.post(self.base + "/adaptive/start", self.request(before), 409)
        self.assertFalse(self.raw.status()["active"])

    async def test_stale_factorial_does_not_revive_its_adverse_subset(self):
        await self.reference()
        await self.factorial_cost([p5.Z, p5.Y, p5.X], 3)
        sidecar = self.raw.recording_path(self.key).with_suffix(".fh6raw.json")
        sidecar.write_bytes(sidecar.read_bytes() + b" ")
        self.assertTrue((await self.report())["history"][0]["stale"])
        guarded = await self.propose()
        self.assertNotEqual(guarded["plan"]["candidate"], [29, 25])
        self.assertEqual(guarded["plan"]["wins"], 0)
        # A deliberate exclusion removes the veto, but contributes no votes.
        await self.post("/api/combo/" + self.key, {"enabled": False})
        fresh = await self.propose()
        self.assertEqual(fresh["plan"]["candidate"], [29, 25])
        self.assertEqual(fresh["rounds"], [])

    async def test_new_search_remembers_adverse_dose_without_importing_votes(self):
        await self.reference()
        original = await self.propose()
        self.assertEqual(original["plan"]["candidate"], [29, 25])
        await self.drive(original, cost=True)
        existing = await self.result()
        self.assertEqual(existing["plan"]["last"], "cost")
        self.assertEqual(existing["rounds"][0]["result"]["costs"], [2])
        self.assertNotEqual(existing["plan"]["candidate"], [29, 25])
        fresh = await self.propose()
        self.assertNotEqual(fresh["plan"]["candidate"], [29, 25])
        self.assertEqual(fresh["rounds"], [])
        self.assertEqual((fresh["plan"]["wins"], fresh["plan"]["spent"]), (0, 0))
        self.assertEqual((await self.report())["adaptive"], [existing])
