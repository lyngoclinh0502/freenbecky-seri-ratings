import urllib.error, urllib.request, gzip, re, html, os, time
from datetime import datetime, timezone
groups = {
"Sapphic Garden": ("https://sapphicgarden.com/series-rating/", ["gap","the-loyal-pin","the-air"], r"(\d+(?:\.\d+)?)\s*จาก\s*([\d,]+)\s*คะแนน"),
"BLGLFlix": ("https://blglflix.com/titles/", ["gap","the-loyal-pin","the-air","uranus2324"], r"(\d+(?:\.\d+)?)\s*(?:/\s*10\s*)?fan score\s*[·•|]?\s*([\d,]+)\s*(?:votes|ratings)"),
"MyDramaList": ("https://mydramalist.com/", ["707221-gap","756591-pin-phak","784758-the-air","754739-uranus-2324","811580-uranus2325-special-version"], r"(\d+(?:\.\d+)?)\s*/\s*10\s*from\s*([\d,]+)\s*users")
}
def download(url):
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent":"FreenBeckyRatingBoard/1.0 (read-only daily rating check)"}), timeout=20) as r:
                if r.headers.get("cf-mitigated") == "challenge":
                    raise ValueError("Cloudflare challenge")
                return r.read(), r.headers.get("Last-Modified")
        except urllib.error.HTTPError as e:
            print("HTTP", e.code, "cf-ray:", e.headers.get("cf-ray"), "cf-mitigated:", e.headers.get("cf-mitigated"))
            if e.code not in (500, 502, 503, 504) or e.headers.get("cf-mitigated") == "challenge" or attempt == 2:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == 2:
                raise
        time.sleep(5 * (attempt + 1))
lines=[datetime.now(timezone.utc).isoformat()]
ok=0
scores={}
import json
from pathlib import Path
ids=["tt23725386","tt31790849","tt36626294","tt28766949"]
try:
    raw, modified=download("https://datasets.imdbws.com/title.ratings.tsv.gz")
    found={x.split("\t")[0]:x.split("\t")[1] for x in gzip.decompress(raw).decode().splitlines() if x.split("\t")[0] in ids}
    lines.append("IMDb dataset Last-Modified: "+str(modified))
except Exception as e:
    found={}
    lines.append("IMDb download: "+str(e))
for key in ids:
    score=found.get(key)
    valid=score is not None and 1<=float(score)<=10
    ok+=int(valid)
    if valid: scores["IMDb/"+key]=float(score)
    lines.append(f"IMDb {key}: "+(score if valid else "NOT VERIFIED"))
for site,(base,slugs,pattern) in groups.items():
    for slug in slugs:
        try:
            time.sleep(3)
            raw,_=download(base+slug+("/" if site!="MyDramaList" else ""))
            source=raw.decode("utf-8","replace")
            source=re.sub(r"<(script|style)\b.*?</\1>"," ",source,flags=re.S|re.I)
            visible=re.sub(r"\s+"," ",html.unescape(re.sub(r"<[^>]+>"," ",source)))
            if re.search(r"request is being verified|just a moment|one moment, please|verify you are human",visible,re.I):
                raise ValueError("Verification page")
            title=re.search(r"<title[^>]*>(.*?)</title>",raw.decode("utf-8","replace"),re.I|re.S)
            lines.append(f"  Page title: {html.unescape(title.group(1))[:160] if title else 'missing'}")
            if site in ("BLGLFlix","Sapphic Garden"):
                hints=list(re.finditer(r"fan\s*score|aggregateRating|ratingValue|คะแนน|จาก\s*[\d,]+",visible,re.I))
                for hint in hints[:8]:
                    lines.append("  Evidence: "+visible[max(0,hint.start()-65):hint.end()+80])
                for h in list(re.finditer(r'"(?:ratingValue|ratingCount)"\s*:\s*"?[\d.,]+',raw.decode("utf-8","replace"),re.I))[:8]:
                    lines.append("  Structured field: "+h.group(0))
            matches=list(set(re.findall(pattern,visible,re.I)))
            if len(matches)!=1 or not 1<=float(matches[0][0])<=10:
                raise ValueError("No unique valid rating match")
            lines.append(f"{site} {slug}: candidate {matches[0][0]}")
            scores[site+"/"+slug]=float(matches[0][0])
            ok+=1
        except Exception as e:
            lines.append(f"{site} {slug}: NOT VERIFIED ({type(e).__name__}: {e})")
lines.append(f"{ok}/16 extracted; page candidates require visual validation")
report="\n".join(lines)
print(report)
if os.getenv("GITHUB_STEP_SUMMARY"):
    with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as f: f.write("\n```\n"+report+"\n```\n")
path=Path("data.json")
data=json.loads(path.read_text()) if path.exists() else {"items":{},"history":[]}
stamp=datetime.now(timezone.utc).isoformat()
day=datetime.now(timezone.utc).astimezone(timezone(__import__("datetime").timedelta(hours=7))).date().isoformat()
for key,item in data["items"].items():
    item["stale"]=key not in scores
    if item["stale"]: item["delta"]=None
for key,score in scores.items():
    old=data["items"].get(key,{})
    previous=[h["scores"][key] for h in sorted(data["history"],key=lambda h:h["day"]) if h["day"]<day and key in h["scores"]]
    baseline=previous[-1] if previous else (old["score"]-old["delta"] if old.get("delta") is not None else old.get("score"))
    data["items"][key]={**old,"score":score,"verified":stamp,"stale":False,"delta":round(score-baseline,1) if baseline is not None else None}
data["checked"]=stamp
merged={}
for h in data["history"]:
    if h["day"]==day:
        merged.update(h["scores"])
merged.update(scores)
if merged:
    data["history"]=[h for h in data["history"] if h["day"]!=day]+[{"day":day,"scores":merged}]
data["coverage"]=len(scores)
data["history"].sort(key=lambda h:h["day"])
tmp=path.with_suffix(".tmp")
tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2))
tmp.replace(path)

