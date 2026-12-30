"""Run from the project root: .venv\\Scripts\\python -m unittest tests.test_banner"""
import unittest
from unittest.mock import AsyncMock, patch

from backend import main


class BannerTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        main.recent_verdicts.clear()
        self.clock = 1000.0
        self.broadcast = AsyncMock()
        for p in (
            patch.dict(main.stream_state, {"source": "a.mp4", "scene_status": "SAFE"}),
            patch.object(main, "save_alert", return_value=1),  # never touch alerts.db
            patch.object(main, "broadcast_ws", self.broadcast),
            patch.object(main.time, "monotonic", lambda: self.clock),
        ):
            p.start()
            self.addCleanup(p.stop)

    async def verdict(self, status, track_id, source="a.mp4"):
        report = {"status": status, "tactical_summary": f"{status} #{track_id}", "anomaly_type": status}
        await main.publish_assessment(report, None, track_id, "person", 0.1, source)
        self.clock += 1
        return main.stream_state["scene_status"]

    async def test_safe_on_other_target_or_sweep_keeps_threat(self):
        await self.verdict("THREAT", 1)
        self.assertEqual(await self.verdict("SAFE", 2), "THREAT")
        self.assertEqual(await self.verdict("ANOMALY", 3), "THREAT")
        self.assertEqual(await self.verdict("SAFE", 0), "THREAT")
        payload = self.broadcast.await_args.args[0]["payload"]
        self.assertEqual(
            (payload["status"], payload["message"], payload["anomaly_type"]),
            ("THREAT", "THREAT #1", "THREAT"),
        )

    async def test_recheck_of_same_target_clears_threat(self):
        await self.verdict("THREAT", 1)
        self.assertEqual(await self.verdict("SAFE", 1), "SAFE")

    async def test_threat_expires(self):
        await self.verdict("THREAT", 1)
        self.clock += main.STATUS_HOLD_SECONDS
        self.assertEqual(await self.verdict("SAFE", 2), "SAFE")
        self.assertNotIn(1, main.recent_verdicts)

    async def test_threat_replaces_safe(self):
        await self.verdict("SAFE", 1)
        self.assertEqual(await self.verdict("THREAT", 2), "THREAT")

    async def test_late_verdict_from_previous_feed_is_ignored(self):
        self.assertEqual(await self.verdict("THREAT", 1, source="old.mp4"), "SAFE")
        self.assertEqual(main.recent_verdicts, {})


if __name__ == "__main__":
    unittest.main()
