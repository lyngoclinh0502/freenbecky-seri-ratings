import urllib.request, gzip, re, html, os, time
from datetime import datetime, timezone
groups = {
"Sapphic Garden": ("https://sapphicgarden.com/series-rating/", ["gap","the-loyal-pin","the-air"], r"(\d+(?:\.\d+)?)\s*จาก\s*([\d,]+)\s*คะแนน"),
"BLGLFlix": ("https://blglflix.com/titles/", ["gap","the-loyal-pin","the-air","uranus2324"], r"(\d+(?:\.\d+)?)\s*(?:/\s*10\s*)?fan score\s*[·•|]?\s*([\d,]+)\s*(?:votes|ratings)"),
"MyDramaList": ("https://mydramalist.com/", ["707221-gap","756591-pin-phak","784758-the-air","754739-uranus-2324","811580-uranus2325-special-version"], r"(\d+(?:\.\d+)?)\s*/\s*10\s*from\s*([\d,]+)\s*users")
}
def download(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent":"FreenBeckyRatingBoard/1.0 (read-only daily rating check)"}), timeout=30) as r:
        return r.read(), r.headers.get("Last-Modified")
lines=[datetime.now(timezone.utc).isoformat()]
ok=0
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
            ok+=1
        except Exception as e:
            lines.append(f"{site} {slug}: NOT VERIFIED ({type(e).__name__}: {e})")
lines.append(f"{ok}/16 extracted; page candidates require visual validation")
report="\n".join(lines)
print(report)
if os.getenv("GITHUB_STEP_SUMMARY"):
    with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as f: f.write("\n```\n"+report+"\n```\n")
raise SystemExit(0 if ok==16 else 1)
