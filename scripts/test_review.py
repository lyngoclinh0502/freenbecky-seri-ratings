"""Mock source and clock only. Each invocation gets a fresh directory and process."""

import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import update as u
from test_engine import KEY, URL, doc

SNAPSHOT = Path("data.json")


def simulate(stamp, candidate):
    now = datetime.fromisoformat(stamp)
    with (
        patch("update.datetime", wraps=datetime) as clock,
        patch("update.time.sleep"),
        patch("update.download") as get,
        patch.object(sys, "argv", ["update.py", "--retry"]),
    ):
        clock.now.side_effect = lambda tz: now.astimezone(tz)
        if candidate == "offline":
            get.side_effect = u.Failure("network")
        else:
            get.return_value = doc(candidate).encode()
        u.main()
        get.assert_called_once()
        if get.call_args.args[0] != URL:
            raise AssertionError("Retry requested an unrelated source")


class Review(unittest.TestCase):
    def setUp(self):
        self.data = u.load(SNAPSHOT)
        self.date = datetime.fromisoformat(self.data["checked"]).astimezone(
            u.BKK
        ) + timedelta(days=1)
        self.day = self.date.date().isoformat()
        # Isolate the pending title. All other titles succeeded on the same day.
        for item in self.data["items"].values():
            item.update(verified=self.day + "T09:15:00+07:00", stale=False)
        self.data.update(checked=self.day + "T09:15:00+07:00", coverage=16)
        self.data["items"][KEY].update(
            score=9.2,
            stale=True,
            verified=self.data["history"][-1]["day"] + "T09:15:00+07:00",
        )
        self.data["coverage"] = 15
        self.before = self.data["items"][KEY].copy()

    def read_again(self, time, score="7.7"):
        # Only data.json is transferred, as when a second job checks out the snapshot.
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "data.json"
            u.save(path, self.data)
            subprocess.run(
                [
                    sys.executable,
                    str(Path(__file__).resolve()),
                    self.day + "T" + time + "+07:00",
                    score,
                ],
                cwd=folder,
                check=True,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.data = u.load(path)
            return self.data["items"][KEY]

    def test_daily_to_noon(self):
        row = self.read_again("09:15:00")
        self.assertEqual(row["review"]["at"], self.day + "T02:15:00+00:00")
        self.assertEqual(row["score"], 9.2)
        self.assertEqual(row["verified"], self.before["verified"])
        self.assertIsNone(row["delta"])
        self.assertNotEqual(self.data["history"][-1]["day"], self.day)
        self.assertEqual(u.targets(self.data, self.day, True), {KEY})
        recovered = self.read_again("12:00:00")
        self.assertNotIn("review", recovered)
        self.assertEqual(recovered["score"], 7.7)
        self.assertEqual(
            self.data["history"][-1], {"day": self.day, "scores": {KEY: 7.7}}
        )
        self.assertFalse(u.targets(self.data, self.day, True))

    def test_boundary_does_not_slide(self):
        first = self.read_again("11:00:00")["review"]
        self.assertEqual(self.read_again("11:59:59")["review"], first)
        self.assertEqual(self.read_again("12:00:00")["score"], 7.7)

    def test_late_workflow_and_outage(self):
        first = self.read_again("11:15:00")["review"]
        self.assertEqual(self.read_again("11:45:00", "offline")["review"], first)
        pending = self.read_again("12:00:00")
        self.assertTrue(pending["stale"])
        self.assertEqual(pending["review"], first)
        self.assertEqual(pending["verified"], self.before["verified"])
        self.assertEqual(self.read_again("12:15:00")["score"], 7.7)

    def test_changed_candidate(self):
        first = self.read_again("09:15:00")["review"]
        second = self.read_again("12:00:00", "7.6")["review"]
        self.assertNotEqual(first["digest"], second["digest"])
        self.assertEqual(second["at"], self.day + "T05:00:00+00:00")
        recovered = self.read_again("12:02:00", "9.1")
        self.assertNotIn("review", recovered)
        self.assertEqual(recovered["score"], 9.1)

    def test_threshold_in_both_directions(self):
        for key in ("IMDb/tt23725386", KEY):
            for old, new in [(9.2, 7.7), (7.7, 9.2), (8.1, 6.6), (6.6, 8.1)]:
                self.assertIsNotNone(
                    u.pending_review(key, {"score": old}, new, self.date)
                )
            self.assertIsNone(u.pending_review(key, {"score": 8.0}, 9.4, self.date))


if __name__ == "__main__":
    simulate(*sys.argv[1:])
