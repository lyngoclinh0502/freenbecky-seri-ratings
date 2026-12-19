"""Scheduler checks run offline. Only disposable snapshots are ever updated."""

import json
import tempfile
import time
import unittest
from argparse import Namespace
from contextlib import chdir, redirect_stdout
from datetime import datetime, timedelta
from io import StringIO
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

import scheduler as s
import update as u
from test_engine import KEY

READS = {k if not k.startswith("IMDb/") else "IMDb" for k in u.URLS}


class Clock:
    now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class Scheduling(unittest.TestCase):
    @patch("scheduler.time.sleep")
    def test_four_independent_queues_finish_first_pass_before_retry(self, _):
        # Block every queue's first read until all four are active.
        started = set()
        barrier = Barrier(4, timeout=5)
        calls = []

        def read(name, seconds):
            platform = name.split("/")[0]
            if platform not in started:
                started.add(platform)
                barrier.wait()
            calls.append(name)
            if name == KEY and calls.count(name) == 1:
                return {"error": "network"}
            return {"values": {}}

        outcomes = s.schedule([*READS, "IMDb", "IMDb", "IMDb"], read)
        self.assertEqual(len(READS), 13)
        self.assertCountEqual(calls[:13], READS)
        self.assertEqual(calls[13:], [KEY])
        self.assertEqual([e["pass"] for e in outcomes[KEY]["trace"]], [1, 2])
        self.assertTrue(all("values" in result for result in outcomes.values()))

    def test_per_source_and_platform_limits(self):
        def hang(name, seconds):
            s.time.sleep(seconds)
            return {"error": "network"}

        for key, expected in [(KEY, [20, 20, 5]), ("IMDb", [40, 40, 25])]:
            clock = Clock()
            with patch("scheduler.time", new=clock):
                result = s.schedule([key], hang)[key]
            self.assertEqual([e["limit"] for e in result["trace"]], expected)
            self.assertEqual(result["attempts"], 3)
        # A long wait for one host cannot consume another host's active budget.
        slow, fast = s.Platform([s.Source(KEY)]), s.Platform([s.Source("IMDb")])
        clock = Clock()
        slow.remaining = 7
        with patch("scheduler.time", new=clock):
            slow.run_pass(1, hang, s.RUN_SECONDS)
            slow.run_pass(2, hang, s.RUN_SECONDS)
            fast.run_pass(1, hang, s.RUN_SECONDS)
        self.assertEqual(slow.sources[0].trace[0]["limit"], 7)
        self.assertEqual(slow.sources[0].outcome["stop"], "budget")
        self.assertEqual(fast.sources[0].trace[0]["limit"], 40)
        self.assertGreater(s.RUN_SECONDS, s.PLATFORM_SECONDS * s.PASSES)
        self.assertLess(s.RUN_SECONDS, 600)

    def test_breaker_cooldown_and_successful_probe(self):
        clock = Clock()
        starts = []

        def recover(name, seconds):
            starts.append(clock.now)
            return {"error": "network"} if len(starts) <= 3 else {"values": {}}

        with patch("scheduler.time", new=clock):
            results = s.schedule(
                [k for k in READS if k.startswith("BLGLFlix/")], recover
            )
        self.assertEqual(starts[:4], [0, 2, 4, 34])
        self.assertEqual(len(starts), 7)
        self.assertTrue(results["BLGLFlix/uranus2324"]["trace"][0]["probe"])
        self.assertTrue(all("values" in r for r in results.values()))

    def test_long_retry_after_only_stops_one_platform(self):
        def throttled(name, seconds):
            return (
                {"error": "rate_limit", "retry_after": 31}
                if name == KEY
                else {"values": {}}
            )

        with patch("scheduler.time.sleep"):
            results = s.schedule(READS, throttled)
        for name, result in results.items():
            if name.startswith("BLGLFlix/"):
                self.assertEqual(result["stop"], "rate_limit")
                self.assertEqual(result["attempts"], int(name == KEY))
            else:
                self.assertIn("values", result)

    def test_hung_blglflix_does_not_starve_imdb_retry(self):
        # Only the test worker hangs. Use real subprocess deadlines and no HTTP.
        calls = []
        finished = []

        def read(name, seconds):
            calls.append(name)
            if name.startswith("BLGLFlix/"):
                result = s.isolated_attempt(name, min(0.25, seconds))
            elif name == "IMDb" and calls.count(name) == 1:
                result = {"error": "network"}
            else:
                result = {"values": {}}
            finished.append(name)
            return result

        with tempfile.TemporaryDirectory() as folder:
            worker = Path(folder) / "read_source.py"
            worker.write_text("import time\ntime.sleep(30)\n")
            # Only compress the scheduler's gaps, never the subprocess clock.
            with (
                patch.object(s, "__file__", str(worker)),
                patch.object(s, "time", wraps=time) as clock,
            ):
                clock.sleep.side_effect = lambda seconds: None
                result = s.schedule(READS, read)
        self.assertCountEqual(calls[:13], READS)
        self.assertCountEqual(finished[:13], READS)
        self.assertEqual(calls[13:], ["IMDb"])
        self.assertEqual([v["limit"] for v in result["IMDb"]["trace"]], [40, 40])
        for name, row in result.items():
            if name.startswith("BLGLFlix/"):
                self.assertEqual(row["attempts"], 1)
                self.assertEqual(row["detail"], "wall_timeout")
                self.assertEqual(row["stop"], "circuit_open")
            else:
                self.assertIn("values", row)
                self.assertNotIn("stop", row)

    def test_stuck_worker_is_terminated(self):
        with tempfile.TemporaryDirectory() as folder:
            worker = Path(folder) / "read_source.py"
            worker.write_text("import time\ntime.sleep(30)\n")
            with patch.object(s, "__file__", str(worker)):
                start = time.monotonic()
                result = s.isolated_attempt(KEY, 0.25)
                self.assertLess(time.monotonic() - start, 4)
            self.assertEqual(result, {"error": "network", "detail": "wall_timeout"})


class Outage(unittest.TestCase):
    def setUp(self):
        self.path = Path("data.json")
        self.original = self.path.read_bytes()
        self.data = u.load(self.path)
        day = datetime.fromisoformat(self.data["checked"]).astimezone(
            u.BKK
        ) + timedelta(days=1)
        self.now = day.replace(hour=9, minute=15, second=0, microsecond=0)
        self.calls = []
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(chdir(folder))
        self.path.write_bytes(self.original)
        self.enterContext(patch("scheduler.time.sleep"))
        self.enterContext(patch("update.isolated_attempt", new=self.read))
        clock = self.enterContext(patch("update.datetime", wraps=datetime))
        clock.now.side_effect = lambda tz: self.now.astimezone(tz)

    def read(self, name, seconds):
        self.calls.append(name)
        if name.split("/")[0] == self.offline:
            return {"error": "network", "detail": "TimeoutError"}
        values = {
            k: [v["score"], 1]
            for k, v in self.data["items"].items()
            if k == name or (name == "IMDb" and k.startswith("IMDb/"))
        }
        return {
            "values": values,
            "observed": self.now.isoformat(),
            "downloaded": self.now.isoformat(),
        }

    def check_outage(self, site, count):
        self.offline = site
        missing = {k for k in u.URLS if k.startswith(site + "/")}
        self.assertEqual(len(missing), count)
        args = Namespace(rollback=None, audit=True, retry=False)
        with self.assertRaises(SystemExit) as failed:
            u.run(args, self.path)
        self.assertEqual(failed.exception.code, 1)
        self.assertEqual(self.path.read_bytes(), self.original)
        audit = json.loads(Path("evidence/live.json").read_text())
        self.assertEqual(audit["before"], audit["after"])
        self.assertEqual(set(audit["sources"]), set(u.URLS))
        for key, row in audit["sources"].items():
            self.assertEqual(row["status"], "FAIL" if key in missing else "PASS")
            self.assertNotIn("budget", (row.get("stop"), row.get("error")))
            if key not in missing:
                self.assertEqual(row["attempts"], 1)
            elif site != "IMDb":
                self.assertEqual(row["stop"], "circuit_open")
        if site == "MyDramaList":
            skipped = audit["sources"]["MyDramaList/811580-uranus2325-special-version"]
            self.assertEqual(skipped["attempts"], 0)
            self.assertEqual(skipped["error"], "circuit_open")
        if site == "BLGLFlix":
            self.assertCountEqual(self.calls, READS)
            self.assertTrue(
                audit["sources"]["BLGLFlix/uranus2324"]["trace"][0]["probe"]
            )

        args.audit = False
        with redirect_stdout(StringIO()) as daily:
            u.run(args, self.path)
        self.assertIn(
            "::warning::Unverified ratings: " + ", ".join(sorted(missing)),
            daily.getvalue(),
        )
        state = u.load(self.path)
        self.assertEqual(state["coverage"], 16 - count)
        self.assertEqual(state["history"][:-1], self.data["history"])
        self.assertEqual(set(state["history"][-1]["scores"]), set(u.URLS) - missing)
        for key, item in state["items"].items():
            self.assertEqual(item["stale"], key in missing)
            if key in missing:
                for field in ("score", "verified"):
                    self.assertEqual(item[field], self.data["items"][key][field])
                self.assertIsNone(item["delta"])
            else:
                self.assertEqual(item["verified"], self.now.isoformat())
        (backup,) = Path("backups").glob("*.json")
        self.assertEqual(backup.read_bytes(), self.original)

        self.now = self.now.replace(hour=12, minute=0)
        self.offline = None
        self.calls.clear()
        args.retry = True
        u.run(args, self.path)
        self.assertCountEqual(self.calls, {"IMDb"} if site == "IMDb" else missing)
        recovered = u.load(self.path)
        self.assertEqual(recovered["coverage"], 16)
        self.assertEqual(recovered["history"][:-1], self.data["history"])
        self.assertEqual(set(recovered["history"][-1]["scores"]), set(u.URLS))
        for key in set(u.URLS) - missing:
            self.assertEqual(recovered["items"][key], state["items"][key])

    def test_blglflix_offline(self):
        self.check_outage("BLGLFlix", 4)

    def test_mydramalist_offline(self):
        self.check_outage("MyDramaList", 5)

    def test_sapphic_garden_offline(self):
        self.check_outage("Sapphic Garden", 3)

    def test_imdb_offline(self):
        self.check_outage("IMDb", 4)
