import copy
import gzip
import io
import socket
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

import scheduler
import transport as t
import update as u

KEY = "BLGLFlix/gap"
URL = u.URLS[KEY]


def in_process(source, seconds):
    """Use the real reader with the test process's mocked sockets and clock."""
    return u.read_once(source, time.monotonic() + seconds)


def doc(value="9.2", title="GAP The Series (2022)", url=URL):
    return f'<title>{title}</title><link rel="canonical" href="{url}"><div class="k-fan-h">{value} fan score · 505 votes</div>'


def error(code, wait="0", body=b""):
    return HTTPError(URL, code, "", {"Retry-After": wait}, io.BytesIO(body))


class Transport(unittest.TestCase):
    def attempt(self, errors):
        response = MagicMock(status=200, url=URL, headers={})
        response.read.return_value = doc().encode()
        response.__enter__.return_value = response
        with (
            patch("transport.urllib.request.build_opener") as build,
            patch("scheduler.time.sleep") as sleep,
            patch("scheduler.time.monotonic", return_value=100.0),
            patch("scheduler.random.uniform", return_value=0.25),
        ):
            opener = build.return_value.open
            opener.side_effect = [*errors, response]
            try:
                result = scheduler.schedule([KEY], in_process)[KEY]
                if "error" in result:
                    raise t.Failure(result["error"])
                return result["values"][KEY]
            finally:
                self.calls = opener.call_count
                self.waits = sleep.call_args_list

    def test_network_recovery(self):
        for e in [
            TimeoutError(),
            socket.gaierror(),
            ConnectionResetError(),
            *[error(x) for x in (500, 502, 503, 504)],
        ]:
            self.assertEqual(self.attempt([e]), [9.2, 505])
            self.assertEqual(self.calls, 2)

    def test_limit_and_retry_after(self):
        self.assertEqual(self.attempt([error(429, "7")]), [9.2, 505])
        self.assertGreaterEqual(self.waits[0].args[0], 7)
        for e in [error(403), error(429, "120"), error(503, body=b"CAPTCHA")]:
            with self.assertRaises(t.Failure):
                self.attempt([e])
            self.assertEqual(self.calls, 1)
        with self.assertRaises(t.Failure):
            self.attempt([TimeoutError()] * 4)
        self.assertEqual(self.calls, 3)
        self.assertGreater(self.waits[1].args[0], self.waits[0].args[0])
        with self.assertRaisesRegex(t.Failure, "budget"):
            t.download(URL, {}, 0)


class Sources(unittest.TestCase):
    def setUp(self):
        self.data = u.load(Path("data.json"))
        self.enterContext(patch("update.isolated_attempt", new=in_process))

    def test_sapphic(self):
        key = "Sapphic Garden/gap"
        self.assertEqual(
            u.extract(key, u.URLS[key], "ทฤษฎี (GAP)", "9.6 จาก 6,624 คะแนน"), 9.6
        )
        with self.assertRaises(t.Failure):
            u.extract(key, u.URLS[key], "ทฤษฎี (The Air)", "9.6 จาก 6,624 คะแนน")

    def test_blgl(self):
        self.assertEqual(
            u.scoped(KEY, doc() + "<aside>2.3 critic score</aside>", {}), 9.2
        )
        for html in [
            doc(url=URL + "wrong"),
            doc(title="GAP The Series (2024)"),
            doc("10.5"),
            doc() + "<div class='k-fan-h'>8.2 fan score · 505 votes</div>",
            doc() + "verify you are human",
            doc() + "cf-chl-",
            doc().replace("k-fan-h", "recommendation"),
            "<html>unknown</html>",
        ]:
            with self.assertRaises(t.Failure):
                u.scoped(KEY, html, {})

    def test_mdl(self):
        k = "MyDramaList/707221-gap"
        self.assertIsNone(
            u.extract(
                k,
                u.URLS[k],
                "GAP (2022) - MyDramaList",
                "Your Rating: 5.0 /10 from 100 users",
            )
        )
        with self.assertRaises(t.Failure):
            u.extract(
                k,
                u.URLS[k],
                "GAP (2022) - MyDramaList",
                "Ratings: 5.0 /10 from 0 users",
            )

    def test_imdb(self):
        head = b"tconst\taverageRating\tnumVotes\n"
        row = b"tt23725386\t8.5\t120\n"
        self.assertEqual(u.imdb(gzip.compress(head + row)), {"tt23725386": (8.5, 120)})
        for raw in [b"broken", gzip.compress(head + row * 2), gzip.compress(head)]:
            report = {}
            with patch("update.download", return_value=raw):
                self.assertFalse(u.collect({"IMDb/tt23725386"}, self.data, report))
            self.assertEqual(report["IMDb/tt23725386"]["status"], "FAIL")

    @patch("scheduler.time.sleep")
    def test_browser_failure_isolated(self, _):
        report = {}
        with (
            patch("update.sync_playwright", side_effect=u.BrowserError("launch")),
            patch(
                "update.download",
                side_effect=[
                    doc()
                    .replace("9.2", "")
                    .replace("</title>", "</title><script></script>")
                    .encode(),
                    doc("9.2", "The Air (2026)", u.URLS["BLGLFlix/the-air"]).encode(),
                ],
            ),
        ):
            results = u.collect({KEY, "BLGLFlix/the-air"}, self.data, report)
        self.assertEqual(report[KEY]["error"], "browser")
        self.assertEqual(set(results), {"BLGLFlix/the-air"})

    @patch("scheduler.time.sleep")
    def test_anomaly(self, _):
        with patch("update.download", return_value=doc("5.1").encode()):
            report = {}
            self.assertFalse(u.collect({KEY}, self.data, report))
            self.data["items"][KEY]["review"] = {
                "digest": report[KEY]["review"]["digest"],
                "at": (datetime.now(UTC) - timedelta(hours=2)).isoformat(),
            }
            self.assertIn(KEY, u.collect({KEY}, self.data, {}))

    def test_snapshot_and_retries(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "data.json"
            with self.assertRaises(FileNotFoundError):
                u.load(path)
            for content in ["{", '{"k":1,"k":1}', "{}"]:
                path.write_text(content)
                with self.assertRaises(ValueError):
                    u.load(path)
            u.save(path, self.data)
            self.assertEqual(u.load(path), self.data)
            with (
                patch("pathlib.Path.read_bytes", side_effect=PermissionError),
                self.assertRaises(PermissionError),
            ):
                u.load(path)
            state = copy.deepcopy(self.data)
            state["items"][KEY]["verified"] = "yesterday"
            with self.assertRaises(ValueError):
                u.save(path, state)
            self.assertEqual(u.load(path), self.data)
        stamp = datetime.fromisoformat(self.data["checked"]) + timedelta(days=5)
        day = stamp.astimezone(u.BKK).date().isoformat()
        before = copy.deepcopy(self.data["history"])
        for _ in range(2):
            pending = u.targets(self.data, day, True)
            self.assertEqual(len(pending), 16)
            u.merge(self.data, day, pending, {}, stamp.isoformat())
        self.assertEqual(before, self.data["history"])
        for _ in range(2):
            u.merge(
                self.data,
                day,
                {KEY},
                {KEY: (9.2, stamp.isoformat())},
                stamp.isoformat(),
            )
        self.assertEqual(len(self.data["history"]), len(before) + 1)
        self.assertNotIn(KEY, u.targets(self.data, day, True))

    def test_backup_and_restore_on_copy(self):
        from argparse import Namespace
        from contextlib import chdir

        with tempfile.TemporaryDirectory() as folder, chdir(folder):
            file = Path("data.json")
            u.save(file, self.data)
            original = file.read_bytes()

            def outage(keys, data, report):
                report.update({key: {"error": "network"} for key in keys})
                return {}

            with (
                patch("update.collect", side_effect=outage),
                patch("update.datetime", wraps=datetime) as clock,
            ):
                clock.now.return_value = datetime.fromisoformat(
                    self.data["checked"]
                ) + timedelta(days=1)
                with redirect_stdout(io.StringIO()) as output:
                    u.run(Namespace(rollback=None, retry=False, audit=False), file)
                self.assertIn("::warning::Unverified ratings:", output.getvalue())
            (backup,) = Path("backups").glob("*.json")
            self.assertEqual(backup.read_bytes(), original)
            self.assertEqual(u.load(file)["coverage"], 0)
            u.run(Namespace(rollback=backup), file)
            restored = u.load(file)
            self.assertEqual(restored["history"], self.data["history"])
            self.assertTrue(all(x["stale"] for x in restored["items"].values()))
