"""Offline acceptance against the checked-in snapshot. Never click RATE."""

import copy
import hashlib
import json
import os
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
            engine = os.getenv("ENGINE", "chromium")
            browser = getattr(p, engine).launch(
                executable_path=shutil.which("chromium")
                if engine == "chromium"
                else None
            )
            self.assertEqual(browser.browser_type.name, engine)
            proof = {
                "engine": engine,
                "version": browser.version,
                "widths": [],
                "screenshots": [],
            }
            print(f"Launching {engine} {browser.version}", flush=True)
            # Exercise the dynamic fallback with an isolated, in-memory DOM.
            raw = f'<title>{TITLE}</title><link rel="canonical" href="{URL}"><body><div itempropx="aggregateRating"></div><script>document.querySelector("div").textContent="{TEXT}"</script>'
            self.assertEqual(u.web(KEY, raw.encode(), browser), (7.7, "Playwright"))
            for w, h in [(1440, 900), (390, 844), (320, 640)]:
                with self.subTest(width=w):
                    page = browser.new_page(viewport={"width": w, "height": h})
                    errors = []
                    page.on("pageerror", lambda e, sink=errors: sink.append(str(e)))
                    page.set_default_timeout(5000)
                    page.add_init_script("""(() => {
                        Object.defineProperty(navigator,'clipboard',{value:{writeText:async s=>window.copied=s}});
                        Object.defineProperty(navigator,'share',{value:async o=>window.shared=o.url});
                    })()""")
                    page.clock.set_fixed_time(datetime.fromisoformat(DATA["checked"]))
                    page.goto(base + "/evidence/staging.html")
                    page.locator(".rating").first.wait_for()
                    page.goto(base + "/")
                    page.locator(".rating").first.wait_for()

                    def snapshot(name, page=page, w=w):
                        self.assertTrue(
                            page.evaluate(
                                "document.documentElement.scrollWidth<=innerWidth"
                            )
                        )
                        shot = OUT / f"{engine}-{name}-{w}.png"
                        page.screenshot(path=shot, full_page=True)
                        proof["screenshots"].append(shot.name)

                    self.assertEqual(
                        set(
                            page.locator(".rating").evaluate_all(
                                "els=>els.map(e=>e.href)"
                            )
                        ),
                        set(u.URLS.values()),
                    )
                    self.assertEqual(page.locator(".rating").count(), 16)
                    page.click("#copy")
                    self.assertTrue(
                        all(
                            url in page.evaluate("window.copied")
                            for url in u.URLS.values()
                        )
                    )
                    page.click("#share")
                    self.assertEqual(page.evaluate("window.shared"), page.url)
                    page.evaluate("""()=>{window.original=JSON.stringify(data);
                        window.resetBoard=()=>{data=JSON.parse(original);
                        for(const x of Object.values(data.items)){x.stale=false;x.verified=data.checked}
                        render()};resetBoard()}""")
                    snapshot("normal")
                    self.assertEqual(page.locator(".stale").count(), 0)
                    page.click("#historyBtn")
                    page.select_option("#period", "All")
                    self.assertGreater(page.locator("#chart circle").count(), 0)
                    page.select_option("#titleFilter", "The Air")
                    page.select_option("#platformFilter", "IMDb")
                    self.assertEqual(page.locator("#overview p").count(), 1)
                    snapshot("history")
                    page.evaluate("""()=>{data.history=[0,1,8,31,91].reverse().map(n=>({
                      day:bangkokDay(Date.now()-n*86400000),scores:JSON.parse(original).history.at(-1).scores
                    }));history()}""")
                    for period, amount in [
                        ("7D", 2),
                        ("30D", 3),
                        ("90D", 4),
                        ("All", 5),
                    ]:
                        page.select_option("#period", period)
                        self.assertEqual(page.locator("#chart circle").count(), amount)
                    snapshot("multiday-simulation")
                    page.click("#boardBtn")
                    card = page.locator("#board section").first
                    for n, label in [
                        (1, "single"),
                        (2, "partial"),
                        (3, "platform"),
                        (16, "all"),
                        (0, "recovered"),
                    ]:
                        page.evaluate(
                            """n=>{resetBoard();for(const i of items.slice(0,n)){
                        const x=data.items[i.key];x.stale=true;x.delta=1}render()}""",
                            n,
                        )
                        self.assertEqual(
                            page.locator(".platform-line .stale").count(),
                            4 if n == 16 else int(n == 3),
                        )
                        self.assertEqual(
                            card.locator(".name-line .stale").count(), n if n < 3 else 0
                        )
                        self.assertEqual(page.locator(".delta").count(), 0)
                        snapshot(label)
                    page.evaluate("""()=>{for(const i of items.slice(0,3))data.items[i.key].stale=true;
                        const x=data.items[items[0].key];x.verified=new Date(Date.parse(x.verified)-3600000).toISOString();render()}""")
                    self.assertEqual(card.locator(".name-line .stale").count(), 3)
                    self.assertEqual(
                        len(set(card.locator(".stale").all_text_contents())), 2
                    )
                    page.evaluate("""()=>{resetBoard();data.items[items[0].key]={verified:null,score:null,stale:true};
                         data.items[items[1].key].delta=-0.1;render()}""")
                    self.assertIn("Not verified", card.inner_text())
                    self.assertEqual(card.locator(".delta").count(), 1)
                    page.clock.set_fixed_time(
                        datetime.fromisoformat(DATA["checked"]) + timedelta(days=4)
                    )
                    page.evaluate("()=>render()")
                    self.assertEqual(page.locator(".delta").count(), 0)
                    self.assertEqual(page.locator(".platform-line .stale").count(), 3)
                    self.assertTrue(
                        page.evaluate(
                            """()=>{try{checkedSnapshot({checked:data.checked,items:{},history:[{day:'<img>',scores:{}}]});return false}catch{return true}}"""
                        )
                    )
                    self.assertFalse(errors)
                    page.close()
                    proof["widths"].append(w)
                    print(f"{engine} {w}px complete", flush=True)
            browser.close()
            self.assertEqual(proof["widths"], [1440, 390, 320])
            self.assertEqual(len(set(proof["screenshots"])), 24)
            (OUT / f"{engine}.json").write_text(json.dumps(proof, indent=2))


if __name__ == "__main__":
    print("Snapshot SHA256", hashlib.sha256(ORIGINAL).hexdigest(), flush=True)
    unittest.main(verbosity=2)
