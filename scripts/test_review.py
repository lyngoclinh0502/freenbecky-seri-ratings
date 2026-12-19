"""Mock source and clock only. Each invocation gets a fresh directory and process."""

import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import update as u
from test_engine import KEY, URL, doc, in_process

SNAPSHOT = Path("data.json")


def simulate(stamp, candidate, mode):
    if SNAPSHOT.resolve() == Path(__file__).resolve().parents[1] / "data.json":
        raise RuntimeError("Simulation requires a disposable copy outside the checkout")
    now = datetime.fromisoformat(stamp)
    # Exercise the full CLI in the morning, then the real --retry selector.
    # Use existing scores for the 15 unaffected titles in this isolated copy.
    items = u.load(SNAPSHOT)["items"]
    original_web = u.web

    def read_web(key, raw, launch, report):
        if key == KEY:
            return original_web(key, raw, launch, report)
        report["votes"] = 1
        return items[key]["score"], "HTTP"

    def download(url, meta, deadline):
        meta["downloaded"] = now.isoformat()
        if url == URL and candidate == "offline":
            raise u.Failure("network")
        return doc(candidate).encode() if url == URL else b""

    argv = ["update.py"] if mode == "daily" else ["update.py", "--retry"]
    with (
        patch("update.datetime", wraps=datetime) as clock,
        patch("scheduler.time.sleep"),
        patch("update.isolated_attempt", new=in_process),
        patch("update.download", side_effect=download) as get,
        patch("update.web", side_effect=read_web),
        patch(
            "update.imdb",
            return_value={tid: (items["IMDb/" + tid]["score"], 1) for tid in u.IDS},
        ),
        patch.object(sys, "argv", argv),
    ):
        clock.now.side_effect = lambda tz: now.astimezone(tz)
        u.main()
        if mode == "daily":
            expected = {
                url for k, url in u.URLS.items() if not k.startswith("IMDb/")
            } | {u.DATASET}
            if sorted(call.args[0] for call in get.call_args_list) != sorted(expected):
                raise AssertionError(
                    "Full refresh must check all titles and share the IMDb download"
                )
        else:
            if get.call_count != (3 if candidate == "offline" else 1):
                raise AssertionError("Unexpected number of attempts")
            if any(call.args[0] != URL for call in get.call_args_list):
                raise AssertionError("Retry requested an unrelated source")


class Review(unittest.TestCase):
    def setUp(self):
        self.data = u.load(SNAPSHOT)
        self.date = datetime.fromisoformat(self.data["checked"]).astimezone(
            u.BKK
        ) + timedelta(days=1)
        self.day = self.date.date().isoformat()
        self.data["items"][KEY].update(score=9.2, stale=False)
        self.data["items"][KEY].pop("review", None)
        self.data["coverage"] = sum(
            not row["stale"] for row in self.data["items"].values()
        )
        self.mode = "daily"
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
                    self.mode,
                ],
                cwd=folder,
                check=True,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.mode = "retry"
            self.data = u.load(path)
            return self.data["items"][KEY]

    def test_daily_to_noon(self):
        row = self.read_again("09:15:00")
        self.assertEqual(row["review"]["at"], self.day + "T02:15:00+00:00")
        self.assertEqual(row["score"], 9.2)
        self.assertEqual(row["verified"], self.before["verified"])
        self.assertIsNone(row["delta"])
        self.assertEqual(self.data["history"][-1]["day"], self.day)
        self.assertEqual(len(self.data["history"][-1]["scores"]), 15)
        self.assertNotIn(KEY, self.data["history"][-1]["scores"])
        self.assertEqual(self.data["coverage"], 15)
        self.assertEqual(u.targets(self.data, self.day, True), {KEY})
        recovered = self.read_again("12:00:00")
        self.assertNotIn("review", recovered)
        self.assertEqual(recovered["score"], 7.7)
        self.assertEqual(self.data["history"][-1]["scores"][KEY], 7.7)
        self.assertEqual(self.data["coverage"], 16)
        self.assertEqual(len(self.data["history"][-1]["scores"]), 16)
        self.assertEqual(self.data["history"][:-1], u.load(SNAPSHOT)["history"])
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
