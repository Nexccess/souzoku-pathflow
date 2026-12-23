"""Submit only changed, live, sitemap-listed pages to IndexNow (not Google)."""
import json, os, re, subprocess, sys, time
from pathlib import Path
import urllib.request, urllib.error, urllib.parse
import xml.etree.ElementTree as ET

HOST = "souzoku.pathflow.org"
KEY = "61c7ac095dd71c941209351328573023"
KEY_FILE = KEY + ".txt"
BASE = "https://" + HOST
API = "https://api.indexnow.org/indexnow"

def read_url(url):
    req = urllib.request.Request(url, headers={"User-Agent":"Nexccess-IndexNow/1.0", "Cache-Control":"no-cache"})
    with urllib.request.urlopen(req, timeout=15) as r:
        if r.status != 200 or r.geturl() != url:
            raise ValueError("Unexpected response URL/status: " + url)
        return r.read(4*1024*1024)

def main():
    if os.environ.get("GITHUB_REPOSITORY") != "Nexccess/souzoku-pathflow" or os.environ.get("GITHUB_RUN_ATTEMPT") != "1":
        raise ValueError("Unexpected repository or rerun: duplicate prevention")
    before, after = os.environ.get("BEFORE_SHA",""), os.environ.get("GITHUB_SHA","")
    if not all(re.fullmatch(r"[0-9a-f]{40}", x) for x in (before, after)) or before == "0"*40:
        raise ValueError("Invalid commit range")
    changed = set(subprocess.check_output(["git","diff","--name-only","--diff-filter=AM",before,after],text=True).splitlines())
    root = ET.parse("sitemap.xml").getroot()
    urls = [n.text for n in root.findall("{http://www.sitemaps.org/schemas/sitemap/0.9}url/{http://www.sitemaps.org/schemas/sitemap/0.9}loc")]
    previous_urls = set()
    if "sitemap.xml" in changed:
        prior = subprocess.check_output(["git","show",before+":sitemap.xml"])
        prior_root = ET.fromstring(prior)
        previous_urls = {n.text for n in prior_root.findall("{http://www.sitemaps.org/schemas/sitemap/0.9}url/{http://www.sitemaps.org/schemas/sitemap/0.9}loc")}
    selected = {}
    for url in urls:
        if not url or not url.startswith(BASE+"/"):
            continue
        p = urllib.parse.urlsplit(url)
        if p.netloc != HOST or p.query or p.fragment:
            continue
        file = "index.html" if p.path == "/" else p.path.lstrip("/")
        if file != "index.html" and not re.fullmatch(r"column/[a-z0-9-]+\.html",file):
            continue
        if Path(file).is_file() and (file in changed or KEY_FILE in changed or ".github/project-c-indexnow-initial-retry" in changed or ("sitemap.xml" in changed and url not in previous_urls)):
            selected[url] = Path(file).read_bytes()
    if not selected:
        print("INDEXNOW_NO_CHANGED_URLS")
        return
    if len(selected)>20:
        raise ValueError("Too many URLs; stop")
    # Wait for Vercel to serve the committed document, not a stale deployment.
    for attempt in range(2):
        try:
            print("INDEXNOW_PREFLIGHT_KEY", flush=True)
            if read_url(BASE+"/"+KEY_FILE).decode("utf-8").strip() != KEY:
                raise ValueError("Key not live")
            for url, text in selected.items():
                print("INDEXNOW_PREFLIGHT_PAGE", url, flush=True)
                if read_url(url).replace(b"\r\n",b"\n") != text.replace(b"\r\n",b"\n"):
                    raise ValueError("Page version not live: " + url)
            break
        except Exception:
            if attempt == 1:
                raise
            print("INDEXNOW_WAITING_FOR_DEPLOYMENT")
            time.sleep(90)
    print("INDEXNOW_POST_ATTEMPT", flush=True)
    payload = {"host":HOST,"key":KEY,"keyLocation":BASE+"/"+KEY_FILE,"urlList":list(selected)}
    req = urllib.request.Request(API,data=json.dumps(payload).encode("utf-8"),headers={"Content-Type":"application/json; charset=utf-8","User-Agent":"Nexccess-IndexNow/1.0"},method="POST")
    with urllib.request.urlopen(req,timeout=20) as r:
        status = r.status
    if status not in (200,202):
        raise ValueError("Unexpected submission status")
    print("INDEXNOW_HTTP",status,"URL_COUNT",len(selected))
    for url in selected: print("INDEXNOW_SUBMITTED",url)
    print("INDEXNOW_RECEIPT_ONLY: not confirmation of indexing or ranking")

if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as e:
        print("INDEXNOW_STOPPED HTTP",e.code,"no automatic resubmission")
        sys.exit(1)
    except Exception as e:
        print("INDEXNOW_STOPPED",type(e).__name__,str(e),"no automatic resubmission")
        sys.exit(1)
