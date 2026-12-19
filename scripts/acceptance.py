"""Offline acceptance against the checked-in snapshot. Never click RATE."""

import copy
import hashlib
import json
import shutil
import threading
import unittest
from datetime import datetime, timedelta
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import update as u
from playwright.sync_api import sync_playwright

PATH = Path("data.json")
ORIGINAL = PATH.read_bytes()
DATA = json.loads(ORIGINAL)
OUT = Path("evidence")
KEY = "MyDramaList/707221-gap"
URL = u.URLS[KEY]
TITLE = "GAP (2022) - MyDramaList"
TEXT = "Ratings: 7.7 /10 from 12,782 users"


class Acceptance(unittest.TestCase):
    def test_source(self):
        self.assertEqual(u.extract(KEY, URL, TITLE, TEXT), 7.7)
        for url, title, text in [
            (URL + "x", TITLE, TEXT),
            (URL, "The Air", TEXT),
            (URL, TITLE, TEXT + " Verify you are human"),
            (URL, TITLE, TEXT + " " + TEXT.replace("7.7", "8.4")),
            (URL, TITLE, TEXT.replace("7.7", "11.7")),
        ]:
            with self.assertRaises(ValueError):
                u.extract(KEY, url, title, text)

    def test_preservation_retry_and_rollback(self):
        state = copy.deepcopy(DATA)
        u.validate(state)
        day = (
            (datetime.fromisoformat(state["history"][-1]["day"]) + timedelta(days=1))
            .date()
            .isoformat()
        )
        stamp = day + "T02:15:00+00:00"
        keys = u.targets(state, day, False)
        self.assertEqual(len(keys), 16)
        u.merge(state, day, keys, {}, stamp)
        self.assertEqual(state["history"], DATA["history"])
        for k, x in state["items"].items():
            self.assertEqual(
                (x["verified"], x["score"]),
                (DATA["items"][k]["verified"], DATA["items"][k]["score"]),
            )
            self.assertTrue(x["stale"] and x["delta"] is None)
        results = {k: (DATA["items"][k]["score"], stamp) for k in keys - {KEY}}
        u.merge(state, day, keys, results, stamp)
        self.assertEqual(u.targets(state, day, True), {KEY})
        self.assertNotIn(KEY, state["history"][-1]["scores"])
        u.merge(state, day, {KEY}, {KEY: (DATA["items"][KEY]["score"], stamp)}, stamp)
        self.assertFalse(u.targets(state, day, True))
        self.assertEqual(state["coverage"], 16)
        self.assertEqual(state["history"][:-1], DATA["history"])
        self.assertEqual(len(state["history"][-1]["scores"]), 16)
        before = copy.deepcopy(state["history"])
        restored = u.rollback(state, copy.deepcopy(DATA))
        self.assertEqual(restored["history"], before)
        self.assertEqual(
            restored["items"][KEY]["verified"], DATA["items"][KEY]["verified"]
        )
        with self.assertRaises(ValueError):
            u.validate({"items": {}, "history": []})

    def test_browser(self):
        OUT.mkdir(exist_ok=True)
        source = Path("index.html").read_text()
        marker = 'fetch("data.json",{cache:"no-store"}).then(r=>{if(!r.ok)throw Error();return r.json()})'
        self.assertIn(marker, source)
        preview = OUT / "staging.html"
        preview.write_text(
            source.replace(
                marker,
                "Promise.resolve(" + ORIGINAL.decode().replace("<", "\\u003c") + ")",
            )
        )
        server = ThreadingHTTPServer(("127.0.0.1", 0), SimpleHTTPRequestHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=shutil.which("chromium"))
            # Exercise the dynamic fallback with an isolated, in-memory DOM.
            raw = f'<title>{TITLE}</title><body><script>document.body.textContent="{TEXT}"</script>'
            self.assertEqual(u.web(KEY, raw.encode(), browser), (7.7, "Playwright"))
            for w, h in [(1440, 900), (390, 844), (320, 640)]:
                with self.subTest(width=w):
                    page = browser.new_page(viewport={"width": w, "height": h})
                    errors = []
                    page.on("pageerror", lambda e, sink=errors: sink.append(str(e)))
                    page.set_default_timeout(5000)
                    page.goto(base + "/evidence/staging.html")
                    page.locator(".rating").first.wait_for()
                    page.goto(base + "/")
                    page.locator(".rating").first.wait_for()
                    self.assertEqual(
                        set(
                            page.locator(".rating").evaluate_all(
                                "els=>els.map(e=>e.href)"
                            )
                        ),
                        set(u.URLS.values()),
                    )
                    self.assertEqual(page.locator(".rating").count(), 16)
                    self.assertTrue(
                        page.evaluate(
                            "document.documentElement.scrollWidth<=innerWidth"
                        )
                    )
                    page.screenshot(path=OUT / f"board-{w}.png", full_page=True)
                    page.click("#historyBtn")
                    page.select_option("#period", "All")
                    self.assertGreater(page.locator("#chart circle").count(), 0)
                    page.select_option("#platformFilter", "IMDb")
                    self.assertEqual(page.locator("#overview p").count(), 1)
                    self.assertTrue(
                        page.evaluate(
                            "document.documentElement.scrollWidth<=innerWidth"
                        )
                    )
                    page.screenshot(path=OUT / f"history-{w}.png", full_page=True)
                    page.click("#boardBtn")
                    page.evaluate("""() => {
                      const rows=items.slice(0,3).map(i=>data.items[i.key])
                      rows.forEach(x=>{x.stale=false})
                      rows[0].stale=true;rows[0].delta=1;render()
                    }""")
                    card = page.locator("#board section").first
                    self.assertEqual(card.locator(".name-line .stale").count(), 1)
                    self.assertEqual(
                        card.locator(".rating").first.locator(".delta").count(), 0
                    )
                    page.evaluate("""() => {
                      const rows=items.slice(0,3).map(i=>data.items[i.key])
                      rows.forEach(x=>{x.stale=true;x.verified=rows[0].verified});render()
                    }""")
                    self.assertEqual(card.locator(".platform-line .stale").count(), 1)
                    self.assertEqual(card.locator(".name-line .stale").count(), 0)
                    page.evaluate("""() => {
                      const x=data.items[items[0].key]
                      x.verified=new Date(Date.parse(x.verified)-3600000).toISOString();render()
                    }""")
                    self.assertEqual(card.locator(".name-line .stale").count(), 3)
                    self.assertEqual(
                        len(set(card.locator(".stale").all_text_contents())), 2
                    )
                    self.assertFalse(errors)
                    page.close()
            browser.close()


if __name__ == "__main__":
    print("Snapshot SHA256", hashlib.sha256(ORIGINAL).hexdigest(), flush=True)
    unittest.main(verbosity=2)
