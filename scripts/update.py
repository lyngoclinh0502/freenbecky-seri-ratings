"""Read-only sources. Run with --audit to leave the snapshot untouched."""

import argparse
import gzip
import html
import json
import re
import shutil
import time
import urllib.request
import zlib
from datetime import UTC, datetime
from http.client import HTTPException
from pathlib import Path
from zoneinfo import ZoneInfo

from playwright.sync_api import Error as BrowserError
from playwright.sync_api import sync_playwright

groups = {
    "Sapphic Garden": (
        "https://sapphicgarden.com/series-rating/",
        ["gap", "the-loyal-pin", "the-air"],
        r"(\d+(?:\.\d+)?)\s*จาก\s*([\d,]+)\s*คะแนน",
    ),
    "BLGLFlix": (
        "https://blglflix.com/titles/",
        ["gap", "the-loyal-pin", "the-air", "uranus2324"],
        r"(\d+(?:\.\d+)?)\s*(?:/\s*10\s*)?fan score\s*[·•|]?\s*([\d,]+)\s*(?:votes|ratings)",
    ),
    "MyDramaList": (
        "https://mydramalist.com/",
        [
            "707221-gap",
            "756591-pin-phak",
            "784758-the-air",
            "754739-uranus-2324",
            "811580-uranus2325-special-version",
        ],
        r"(\d+(?:\.\d+)?)\s*/\s*10\s*from\s*([\d,]+)\s*users",
    ),
}

BKK = ZoneInfo("Asia/Bangkok")
DATASET = "https://datasets.imdbws.com/title.ratings.tsv.gz"
IDS = ["tt23725386", "tt31790849", "tt36626294", "tt28766949"]
TITLES = [
    r"GAP",
    r"The Loyal Pin",
    r"The Air",
    r"Uranus\s*2324",
    r"Uranus\s*2325 Special Version",
]
URLS = {
    site + "/" + slug: base + slug + ("" if site == "MyDramaList" else "/")
    for site, (base, slugs, _) in groups.items()
    for slug in slugs
}
URLS.update({"IMDb/" + i: "https://www.imdb.com/title/" + i + "/" for i in IDS})
BLOCK = r"just a moment|verify you are human|request is being verified|one moment, please|access denied|captcha challenge"
UA = "FreenBeckyRatingBoard/1.4 (read-only daily rating check)"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def download(url):
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.build_opener(NoRedirect).open(request, timeout=60) as r:
        if r.status != 200 or r.url != url or r.headers.get("cf-mitigated"):
            raise ValueError("restricted or unexpected response")
        return r.read()


def rating(value, votes):
    if not re.fullmatch(r"(?:[1-9]|10)(?:\.\d)?", value) or float(value) > 10:
        raise ValueError("invalid score")
    if not re.fullmatch(r"[1-9]\d*|[1-9]\d{0,2}(?:,\d{3})+", votes):
        raise ValueError("invalid vote count")
    return float(value)


def imdb(raw):
    scores = {}
    rows = iter(gzip.decompress(raw).splitlines())
    if next(rows) != b"tconst\taverageRating\tnumVotes":
        raise ValueError("unexpected dataset schema")
    wanted = {i.encode() for i in IDS}
    for row in rows:
        if row.partition(b"\t")[0] in wanted:
            tid, value, count = row.decode().split("\t")
            if tid in scores:
                raise ValueError("duplicate ID")
            scores[tid] = rating(value, count)
    return scores


def extract(key, url, title, body):
    if url != URLS[key] or re.search(BLOCK, title + " " + body, re.IGNORECASE):
        raise ValueError("wrong URL or access challenge")
    site, slug = key.split("/")
    _, slugs, pattern = groups[site]
    index = slugs.index(slug)
    name = TITLES[index]
    year = (2022, 2024, 2026, 2024, 2026)[index]
    identity = {
        "Sapphic Garden": r"^[^()]+\(" + name + r"\)",
        "BLGLFlix": "^" + name + r"(?= The Series | GL:| \()",
        "MyDramaList": "^" + name + rf" \({year}\) - MyDramaList$",
    }[site]
    if site == "MyDramaList":
        pattern = r"Ratings:\s*" + pattern
    if not re.search(identity, title.strip(), re.IGNORECASE):
        raise ValueError("unexpected title")
    matches = set(
        re.findall(r"(?<![\w.,+-])" + pattern, " ".join(body.split()), re.IGNORECASE)
    )
    if len(matches) > 1:
        raise ValueError("conflicting ratings")
    return rating(*matches.pop()) if matches else None


def web(key, raw, browser):
    url = URLS[key]
    source = raw.decode()
    title = re.search(r"<title[^>]*>(.*?)</title>", source, re.IGNORECASE | re.DOTALL)
    clean = re.sub(
        r"<(script|style)\b.*?</\1>", " ", source, flags=re.DOTALL | re.IGNORECASE
    )
    body = html.unescape(re.sub("<[^>]+>", " ", clean))
    value = extract(key, url, html.unescape(title[1]) if title else "", body)
    if value is not None:
        return value, "HTTP"
    # Render only missing dynamic content. Never retry a denial or submit forms.
    page = browser.new_page(user_agent=UA, service_workers="block")
    origin = url.split("/", 3)[2]

    def route(r):
        req = r.request
        if req.url == url and req.resource_type == "document":
            return r.fulfill(body=raw, content_type="text/html; charset=utf-8")
        if (
            req.method == "GET"
            and req.url.startswith("https://" + origin + "/")
            and req.resource_type in ("script", "xhr", "fetch", "stylesheet")
        ):
            return r.continue_()
        r.abort()

    try:
        page.route("**/*", route)
        page.goto(url, timeout=25000)
        page.wait_for_timeout(1500)
        value = extract(key, page.url, page.title(), page.locator("body").inner_text())
        if value is None:
            raise ValueError("no rating")
        return value, "Playwright"
    finally:
        page.close()


def collect(keys):
    results = {}
    if any(k.startswith("IMDb/") for k in keys):
        try:
            rows = imdb(download(DATASET))
            for tid in IDS:
                key = "IMDb/" + tid
                if key in keys and tid in rows:
                    results[key] = (rows[tid], datetime.now(UTC).isoformat())
                    print(key, rows[tid], DATASET, flush=True)
        except (
            ValueError,
            OSError,
            HTTPException,
            EOFError,
            zlib.error,
            StopIteration,
            BrowserError,
        ) as exc:
            print("IMDb dataset:", exc)
    pages = [k for k in URLS if k in keys and not k.startswith("IMDb/")]
    if pages:
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=shutil.which("chromium"))
            for key in pages:
                try:
                    value, method = web(key, download(URLS[key]), browser)
                    results[key] = (value, datetime.now(UTC).isoformat())
                    print(URLS[key], method, value, flush=True)
                except (
                    ValueError,
                    OSError,
                    HTTPException,
                    EOFError,
                    zlib.error,
                    StopIteration,
                    BrowserError,
                ) as exc:
                    print(URLS[key], str(exc)[:180], flush=True)
                time.sleep(2)
            browser.close()
    return results


def validate(data):
    days = [row["day"] for row in data["history"]]
    if not days or days != sorted(set(days)) or set(data["items"]) != set(URLS):
        raise ValueError("incomplete snapshot or duplicate history")
    for row in data["history"]:
        if datetime.strptime(row["day"], "%Y-%m-%d").date().isoformat() != row["day"]:
            raise ValueError("invalid date")
        for key, score in row["scores"].items():
            if (
                key not in URLS
                or type(score) not in (float, int)
                or not 1 <= score <= 10
            ):
                raise ValueError("invalid history")
    for item in data["items"].values():
        if (
            not datetime.fromisoformat(item["verified"]).tzinfo
            or type(item["score"]) not in (float, int)
            or not 1 <= item["score"] <= 10
        ):
            raise ValueError("invalid saved rating")


def targets(data, day, retry):
    if not retry:
        return set(URLS)
    return {
        k
        for k, v in data["items"].items()
        if v.get("stale")
        or datetime.fromisoformat(v["verified"]).astimezone(BKK).date().isoformat()
        != day
    }


def merge(data, day, keys, results, stamp):
    validate(data)
    history = data["history"]
    if history[-1]["day"] > day or not results.keys() <= keys:
        raise ValueError("inconsistent update")
    if results and history[-1]["day"] != day:
        history.append({"day": day, "scores": {}})
    for key in keys:
        item = data["items"][key]
        item.update(stale=True, delta=None)
        if key not in results:
            continue
        score, verified = results[key]
        if datetime.fromisoformat(verified).astimezone(BKK).date().isoformat() != day:
            raise ValueError("check crossed Bangkok midnight")
        previous = next(
            (
                r["scores"][key]
                for r in reversed(history)
                if r["day"] < day and key in r["scores"]
            ),
            None,
        )
        item.update(
            score=score,
            verified=verified,
            stale=False,
            delta=None if previous is None else round(score - previous, 1),
        )
        history[-1]["scores"][key] = score
    data.update(
        checked=stamp, coverage=sum(not i["stale"] for i in data["items"].values())
    )
    validate(data)


def save(path, data):
    validate(data)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    temp.replace(path)


def rollback(current, backup):
    validate(current)
    validate(backup)
    # Keep later verified samples, including those absent from the backup.
    rows = {r["day"]: r for r in current["history"]}
    for row in backup["history"]:
        target = rows.setdefault(row["day"], row)
        for k, v in row["scores"].items():
            target["scores"].setdefault(k, v)
    backup["history"] = [rows[d] for d in sorted(rows)]
    for item in backup["items"].values():
        item.update(stale=True, delta=None)
    backup["coverage"] = 0
    return backup


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--retry", action="store_true")
    mode.add_argument("--audit", action="store_true")
    mode.add_argument("--rollback", type=Path)
    args = parser.parse_args()
    path = Path("data.json")
    data = json.loads(path.read_text())
    validate(data)
    if args.rollback:
        save(path, rollback(data, json.loads(args.rollback.read_text())))
        return
    day = datetime.now(BKK).date().isoformat()
    keys = targets(data, day, args.retry)
    if not keys:
        print("No pending ratings")
        return
    results = collect(keys)
    missing = sorted(keys - results.keys())
    print(f"{len(results)}/{len(keys)} verified. Missing: {missing}")
    if args.audit:
        raise SystemExit(bool(missing))
    merge(data, day, keys, results, datetime.now(UTC).isoformat())
    save(path, data)
    if missing:
        print("::warning::Unverified ratings: " + ", ".join(missing))


if __name__ == "__main__":
    main()
