"""Read-only sources. Run with --audit to leave the snapshot untouched."""

import argparse
import fcntl
import gzip
import hashlib
import html
import json
import os
import re
import shutil
import tempfile
import time
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from zoneinfo import ZoneInfo

from playwright.sync_api import Error as BrowserError
from playwright.sync_api import sync_playwright
from transport import BLOCK, UA, Failure, download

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


def rating(value, votes):
    if not re.fullmatch(r"(?:[1-9]|10)(?:\.\d)?", value) or float(value) > 10:
        raise Failure("extraction")
    if not re.fullmatch(r"[1-9]\d*|[1-9]\d{0,2}(?:,\d{3})+", votes):
        raise Failure("extraction")
    return float(value)


def imdb(raw):
    scores = {}
    content = gzip.GzipFile(fileobj=BytesIO(raw)).read(128 * 1024**2 + 1)
    if len(content) > 128 * 1024**2:
        raise Failure("oversize")
    rows = iter(content.splitlines())
    if next(rows) != b"tconst\taverageRating\tnumVotes":
        raise ValueError("unexpected dataset schema")
    wanted = {i.encode() for i in IDS}
    for row in rows:
        if row.partition(b"\t")[0] in wanted:
            tid, value, count = row.decode().split("\t")
            if tid in scores:
                raise ValueError("duplicate ID")
            scores[tid] = rating(value, count), int(count)
    return scores


def extract(key, url, title, body, meta=None):
    if url != URLS[key] or re.search(BLOCK, title + " " + body, re.IGNORECASE):
        raise Failure("identity" if url != URLS[key] else "access")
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
        raise Failure("identity")
    if any(int(y) != year for y in re.findall(r"\b(20[0-2]\d)\b", title)):
        raise Failure("identity")
    if meta is not None:
        meta["identity"] = True
    matches = set(
        re.findall(r"(?<![\w.,+-])" + pattern, " ".join(body.split()), re.IGNORECASE)
    )
    if len(matches) > 1:
        raise Failure("conflict")
    if not matches:
        return None
    score, votes = matches.pop()
    value = rating(score, votes)
    if meta is not None:
        meta["votes"] = int(votes.replace(",", ""))
    return value


def scoped(key, source, meta):
    site = key.split("/")[0]
    title = re.search(r"<title[^>]*>(.*?)</title>", source, re.IGNORECASE | re.DOTALL)
    if re.search(BLOCK, source, re.IGNORECASE) or (
        title and "captcha" in title[1].lower()
    ):
        raise Failure("access")
    if not title:
        raise Failure("structure")
    canon = re.findall(
        r'<link\s+rel=["\x27]canonical["\x27]\s+href=["\x27]([^"\x27]+)',
        source,
        re.IGNORECASE,
    )
    if canon != [URLS[key]]:
        raise Failure("identity")
    marker = {
        "Sapphic Garden": "ratebox__score",
        "BLGLFlix": "k-fan-h",
        "MyDramaList": "aggregateRating",
    }[site]
    clean = re.sub(
        r"<!--.*?-->|<(script|style|aside|template)\b.*?</\1>",
        " ",
        source,
        flags=re.DOTALL | re.IGNORECASE,
    )
    boxes = re.findall(
        r'<div\b[^>]*(?:class|itempropx?)=["\x27]'
        + marker
        + r'["\x27][^>]*>(.*?)</div>',
        clean,
        re.DOTALL | re.IGNORECASE,
    )
    text = " ".join(html.unescape(re.sub("<[^>]*>", " ", box)) for box in boxes)
    value = extract(key, URLS[key], html.unescape(title[1]), text, meta)
    if value is None:
        if not boxes:
            raise Failure("structure")
        if not re.search(r"<script\b", source, re.IGNORECASE):
            raise Failure("extraction")
    return value


def web(key, raw, browser, meta=None):
    if meta is None:
        meta = {}
    url = URLS[key]
    value = scoped(key, raw.decode(), meta)
    if value is not None:
        return value, "HTTP"
    meta["method"] = "Playwright"
    # Reuse the allowed document. Only static scripts and styles from this origin.
    browser = browser() if callable(browser) else browser
    page = browser.new_page(user_agent=UA, service_workers="block")
    origin = url.split("/", 3)[2]

    def route(r):
        req = r.request
        if req.url == url and req.resource_type == "document" and req.method == "GET":
            return r.fulfill(body=raw, content_type="text/html; charset=utf-8")
        if (
            req.method == "GET"
            and req.url.startswith("https://" + origin + "/")
            and req.resource_type in ("script", "stylesheet")
            and not re.search("vote|rating|ajax", req.url, re.IGNORECASE)
        ):
            response = r.fetch(max_redirects=0, timeout=8000)
            if response.status == 200:
                return r.fulfill(response=response)
        r.abort()

    try:
        page.context.route("**/*", route)
        page.context.route_web_socket("**/*", lambda ws: ws.close())
        page.goto(url, timeout=15000)
        page.wait_for_timeout(1500)
        if page.url != url:
            raise Failure("identity")
        value = scoped(key, page.content(), meta)
        if value is None:
            raise Failure("extraction")
        return value, "Playwright"
    finally:
        page.close()


def pending_review(key, old, score, observed):
    """Preserve the first matching observation across jobs, including early retries."""
    if old.get("score") is None:
        return None
    if abs(Decimal(str(score)) - Decimal(str(old["score"]))) < Decimal("1.5"):
        return None
    digest = hashlib.sha256(f"{key}:{score}".encode()).hexdigest()
    prior = old.get("review")
    if not prior or prior["digest"] != digest:
        return {"digest": digest, "at": observed.isoformat()}
    if observed - timestamp(prior["at"]) < timedelta(minutes=60):
        return prior
    return None


def collect(keys, data, report):
    results = {}
    deadline = time.monotonic() + 480
    with ExitStack() as stack:
        browser = None
        attempted = False

        def launch():
            nonlocal browser, attempted
            if not attempted:
                attempted = True
                pw = stack.enter_context(sync_playwright())
                browser = pw.chromium.launch(
                    executable_path=shutil.which("chromium"), timeout=15000
                )
                stack.callback(browser.close)
            if browser is None:
                raise Failure("browser")
            return browser

        dataset = {}
        imdb_error = None
        rows = None
        paused = set()
        for key in sorted(keys):
            official = key.startswith("IMDb/")
            rec = report[key] = {
                "url": URLS[key],
                "method": "IMDb Official Dataset" if official else "HTTP",
                "identity": False,
                "status": "FAIL",
                "http": None,
            }
            try:
                if time.monotonic() >= deadline:
                    raise Failure("budget")
                if official:
                    rec["source"] = DATASET
                    if rows is None and not imdb_error:
                        try:
                            rows = imdb(download(DATASET, dataset, deadline))
                        except Failure as exc:
                            imdb_error = str(exc)
                        except Exception:  # noqa: BLE001 - isolate malformed external responses
                            imdb_error = "dataset"
                    rec.update(dataset)
                    if imdb_error:
                        raise Failure(imdb_error)
                    tid = key.split("/")[1]
                    if tid not in rows:
                        raise Failure("identity")
                    value, rec["votes"] = rows[tid]
                    rec["identity"] = True
                else:
                    if key.split("/")[0] in paused:
                        raise Failure("rate_limit")
                    time.sleep(2)
                    raw = download(URLS[key], rec, deadline)
                    value, rec["method"] = web(key, raw, launch, rec)
                rec["rating"] = value
                observed = datetime.now(UTC)
                review = pending_review(key, data["items"][key], value, observed)
                if review:
                    rec["review"] = review
                    raise Failure("anomaly_review")
                rec["status"] = "PASS"
                results[key] = (value, observed.isoformat())
            except Failure as e:
                rec["error"] = str(e)
                if str(e) == "rate_limit":
                    paused.add(key.split("/")[0])
            except BrowserError:
                rec["error"] = "browser"
            except Exception:  # noqa: BLE001 - isolate malformed external responses
                rec["error"] = "structure" if rec["method"] == "HTTP" else "browser"
            rec["checked"] = datetime.now(BKK).isoformat()
            print(key, rec["status"], rec.get("error", ""), flush=True)
    return results


def reject_constant(_):
    raise ValueError("invalid JSON number")


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def load(path):
    data = json.loads(
        path.read_bytes(), object_pairs_hook=unique, parse_constant=reject_constant
    )
    validate(data)
    return data


def timestamp(value):
    stamp = datetime.fromisoformat(value)
    if not stamp.tzinfo:
        raise ValueError("timestamp requires timezone")
    return stamp


def validate(data):
    if not data.get("items"):
        raise ValueError("empty items")
    checked = timestamp(data["checked"])
    days = [row["day"] for row in data["history"]]
    if not days or days != sorted(set(days)) or set(data["items"]) != set(URLS):
        raise ValueError("incomplete snapshot or duplicate history")
    for row in data["history"]:
        if (
            not row["scores"]
            or datetime.strptime(row["day"], "%Y-%m-%d").date().isoformat()
            != row["day"]
        ):
            raise ValueError("invalid history day")
        for key, score in row["scores"].items():
            if (
                key not in URLS
                or type(score) not in (float, int)
                or not 1 <= score <= 10
            ):
                raise ValueError("invalid history")
    for item in data["items"].values():
        if type(item["stale"]) != bool:
            raise ValueError("invalid stale flag")
        delta = item.get("delta")
        if delta is not None and (
            type(delta) not in (float, int) or not -9 <= delta <= 9
        ):
            raise ValueError("invalid delta")
        for field in ("downloaded", "datasetModified"):
            if item.get(field) is not None:
                timestamp(item[field])
        if "review" in item:
            if timestamp(item["review"]["at"]) > checked:
                raise ValueError("future review")
            if not re.fullmatch("[0-9a-f]{64}", item["review"]["digest"]):
                raise ValueError("bad review")
        if (
            item["verified"] is None
            and item["score"] is None
            and item["stale"]
            and delta is None
        ):
            continue
        if (
            timestamp(item["verified"]) > checked
            or type(item["score"]) not in (float, int)
            or not 1 <= item["score"] <= 10
        ):
            raise ValueError("invalid saved rating")
    if type(data["coverage"]) != int or data["coverage"] != sum(
        not i["stale"] for i in data["items"].values()
    ):
        raise ValueError("invalid coverage")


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
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w") as tmp:
        json.dump(data, tmp, ensure_ascii=False, indent=2, allow_nan=False)
        tmp.flush()
        os.fsync(tmp.fileno())
    Path(tmp.name).replace(path)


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


def run(args, path):
    original = path.read_bytes()
    data = load(path)
    if args.rollback:
        save(path, rollback(data, load(args.rollback)))
        return
    start = datetime.now(BKK)
    day = start.date().isoformat()
    if timestamp(data["checked"]) > start or data["history"][-1]["day"] > day:
        raise ValueError("future snapshot")
    keys = targets(data, day, args.retry)
    report = {}
    if not keys:
        print("No pending ratings")
        return
    results = collect(keys, data, report)
    missing = sorted(keys - results.keys())
    now = datetime.now(BKK)
    summary = {
        "start": start.isoformat(),
        "end": now.isoformat(),
        "seconds": (now - start).total_seconds(),
        "run": os.getenv("GITHUB_RUN_ID"),
        "commit": os.getenv("GITHUB_SHA"),
        "sources": report,
        "before": hashlib.sha256(original).hexdigest(),
        "after": hashlib.sha256(path.read_bytes()).hexdigest(),
    }
    print(f"{len(results)}/{len(keys)} verified. Missing: {missing}")
    if summary["before"] != summary["after"]:
        raise ValueError("concurrent change")
    if args.audit:
        if summary["run"]:
            summary["link"] = (
                "https://github.com/lyngoclinh0502/freenbecky-seri-ratings/actions/runs/"
                + summary["run"]
            )
        out = Path("evidence")
        out.mkdir(exist_ok=True)
        (out / "live.json").write_text(json.dumps(summary, indent=2))
        raise SystemExit(bool(missing))
    if day != now.date().isoformat():
        raise ValueError("check crossed midnight")
    merge(data, day, keys, results, now.isoformat())
    for key, rec in report.items():
        item = data["items"][key]
        if key in missing:
            item["error"] = rec["error"]
            if "review" in rec:
                item["review"] = rec["review"]
        else:
            item.pop("review", None)
            item.pop("error", None)
            if key.startswith("IMDb/"):
                item["downloaded"] = rec["downloaded"]
                item["datasetModified"] = rec.get("last_modified")
    backup = Path("backups")
    backup.mkdir(exist_ok=True)
    with (backup / (start.strftime("%Y%m%dT%H%M%S%f") + ".json")).open("xb") as f:
        f.write(original)
        f.flush()
        os.fsync(f.fileno())
    save(path, data)
    if missing:
        print("::warning::Unverified ratings: " + ", ".join(missing))


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--retry", action="store_true")
    mode.add_argument("--audit", action="store_true")
    mode.add_argument("--rollback", type=Path)
    args = parser.parse_args()
    path = Path("data.json")
    with path.open() as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if os.fstat(f.fileno()).st_ino != path.stat().st_ino:
            raise ValueError("snapshot changed")
        run(args, path)


if __name__ == "__main__":
    main()
