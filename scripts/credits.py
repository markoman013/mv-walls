"""Find where every wallpaper came from and write the credits (run by .github/workflows/credits.yml).

For each photo in manifest.json it looks the photo up at the approved sources (Wikimedia Commons,
The Met, NGA, SMK, ESA/Hubble, ESA/Webb, NASA) by title and author, and checks the match by
comparing the source's small image with our thumbnail. Writes:
  .github/credits/credits.json            file -> {src, title, by, lic, lic_url, url, how}
  CREDITS.md              the public credits page, by collection
  .github/credits/credits-unresolved.txt  photos with no traceable source (the ones to remove or replace)
Photos already in credits.json are skipped, so a re-run only looks up new or unresolved ones.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock

from PIL import Image

Image.MAX_IMAGE_PIXELS = 80_000_000  # never decode huge originals (ran the runner out of memory)
ROOT = Path(".")
DATA = ROOT / ".github" / "credits"  # credits.json, credits-tried.json, credits-unresolved.txt
UA = "mv-wallpapers-credits/1.0 (https://github.com/markoman013/mv-walls)"
NGA_DATA = Path(os.environ.get("NGA_DATA", "nga/data"))
RECHECK = os.environ.get("RECHECK", "false") == "true"  # look up everything again
DEADLINE = time.time() + int(os.environ.get("RUN_SECONDS") or 5 * 3600)
LOCK = Lock()
# Second pass: a deeper look at the photos the first pass couldn't trace (prefix search, the
# author's other uploads, wider crop matching). Its misses are kept in credits-tried2.json.
SECOND = os.environ.get("SECOND_PASS", "false") == "true"
csv.field_size_limit(10**9)


# ---------- helpers ----------

def get(url: str, tries: int = 4, pause: float = 0.0, limit: int = 0) -> bytes:
    for n in range(tries):
        try:
            if pause:
                time.sleep(pause)
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=90) as r:
                if limit:
                    if int(r.headers.get("Content-Length") or 0) > limit:
                        return b""  # a full-size original, not a preview: skip
                    data = r.read(limit + 1)
                    return b"" if len(data) > limit else data
                return r.read()
        except Exception:
            if n == tries - 1:
                raise
            time.sleep(3 * (n + 1))
    return b""


def getj(url: str, **kw) -> dict:
    try:
        return json.loads(get(url, **kw))
    except Exception as e:
        print(f"  ! {url[:120]}: {e}")
        return {}


def slug(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    s = re.sub(r"\(.*?\)", "", s.lower())
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:60].strip("-")


def strip_html(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s or "")
    return re.sub(r"\s+", " ", s).strip()


def words(s: str) -> set[str]:
    return {w for w in slug(s).split("-") if len(w) > 2}


def overlap(a: str, b: str) -> float:
    wa, wb = words(a), words(b)
    return len(wa & wb) / len(wa) if wa else 0.0


def parse_name(f: str) -> tuple[str, str]:
    """wallpapers/c/title--author~tag.jpg -> (title slug, author slug)"""
    stem = Path(f).stem.split("~")[0]
    title, _, author = stem.partition("--")
    title = re.sub(r"-\d+$", "", title)  # -2, -3 or an id added for duplicates
    return title, author


# ---------- image check ----------

def small_gray(img: Image.Image) -> list[float]:
    g = img.convert("L").resize((64, 36), Image.BILINEAR)
    px = list(g.getdata())
    m = sum(px) / len(px)
    sd = (sum((p - m) ** 2 for p in px) / len(px)) ** 0.5 or 1.0
    return [(p - m) / sd for p in px]


def crops(img: Image.Image) -> list[Image.Image]:
    """16:9 crops at several positions, plus a slightly zoomed one (our crops follow the subject)."""
    w, h = img.size
    out = []
    if w * 9 >= h * 16:  # wider than 16:9: cut the sides
        cw = h * 16 // 9
        for fx in (0.5, 0.0, 1.0, 0.25, 0.75):
            x = int((w - cw) * fx)
            out.append(img.crop((x, 0, x + cw, h)))
    else:  # taller: cut top/bottom
        ch = w * 9 // 16
        for fy in (0.25, 0.5, 0.0, 0.75, 1.0, 0.125):
            y = int((h - ch) * fy)
            out.append(img.crop((0, y, w, y + ch)))
    base = out[0]
    bw, bh = base.size
    for z in (0.9, 0.8):
        zw, zh = int(bw * z), int(bh * z)
        out.append(base.crop(((bw - zw) // 2, (bh - zh) // 2, (bw - zw) // 2 + zw, (bh - zh) // 2 + zh)))
    return out


def similarity(ours: list[float], url: str) -> float:
    try:
        data = get(url, tries=2, limit=12_000_000)
        if not data:
            return -1.0
        img = Image.open(io.BytesIO(data))
        img.draft("L", (512, 512))  # JPEGs decode straight at a small size
        img.load()
        img.thumbnail((640, 640))
    except Exception:
        return -1.0
    best = -1.0
    for c in crops(img):
        v = small_gray(c)
        best = max(best, sum(a * b for a, b in zip(ours, v)) / len(v))
    return best


def our_pixels(f: str) -> list[float] | None:
    # wallpapers/... in git is the small preview of the photo (the full one lives on R2).
    for p in (ROOT / f,):
        if p.exists():
            try:
                return small_gray(Image.open(p))
            except Exception:
                pass
    return None


SAME = 0.88     # same picture
LIKELY = 0.75   # same picture if the title or author also matches


# ---------- Wikimedia Commons ----------

WIKI = "https://commons.wikimedia.org/w/api.php"


def wiki(params: dict) -> dict:
    q = urllib.parse.urlencode({"format": "json", "formatversion": 2, **params})
    return getj(f"{WIKI}?{q}", pause=0.15)


def commons_candidates(query: str, n: int = 15) -> list[dict]:
    data = wiki({"action": "query", "generator": "search", "gsrnamespace": 6, "gsrlimit": n,
                 "gsrsearch": query, "prop": "imageinfo",
                 "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 400})
    out = []
    for p in (data.get("query") or {}).get("pages", []):
        if not p.get("imageinfo"):
            continue
        ii = p["imageinfo"][0]
        meta = ii.get("extmetadata") or {}
        val = lambda k: strip_html((meta.get(k) or {}).get("value", ""))
        out.append({
            "name": re.sub(r"\.[a-z]+$", "", p["title"].removeprefix("File:"), flags=re.I),
            "artist": val("Artist"), "credit": val("Credit"),
            "lic": val("LicenseShortName"), "lic_url": val("LicenseUrl"),
            "url": ii.get("descriptionurl", ""), "thumb": ii.get("thumburl") or ii.get("url"),
            "w": ii.get("width", 0), "h": ii.get("height", 0),
        })
    return out


def pick(item: dict, ours: list[float] | None, cands: list[dict], title_key: str, artist_key: str) -> tuple[dict, str] | None:
    title, author = parse_name(item["f"])
    scored = []
    for c in cands:
        t_exact = slug(c[title_key]) == title or slug(re.sub(r"\s*-\s*Google Art Project.*$", "", c[title_key])) == title
        a_match = bool(author) and (slug(c[artist_key]).startswith(author[:20]) or author.startswith(slug(c[artist_key])[:20] or "~"))
        t_ov = overlap(title, c[title_key])
        if not (t_exact or a_match or t_ov >= 0.5):
            continue
        scored.append((t_exact, a_match, t_ov, c))
    scored.sort(key=lambda s: (s[0], s[1], s[2]), reverse=True)
    for t_exact, a_match, t_ov, c in scored[:6]:
        sim = similarity(ours, c["thumb"]) if ours and c.get("thumb") else -1.0
        if sim >= SAME:
            return c, f"image {sim:.2f}"
        if sim >= LIKELY and (t_exact or a_match):
            return c, f"image {sim:.2f} + {'title' if t_exact else 'author'}"
        if sim < 0 and t_exact and a_match:  # couldn't compare pictures; name and author both match
            return c, "title + author"
    return None


def from_commons(item: dict, ours) -> dict | None:
    title, author = parse_name(item["f"])
    t = title.replace("-", " ")
    a = author.replace("-", " ")
    queries = [f'intitle:"{t}"' if len(t) > 3 else t, t]
    if a:
        queries += [f"{t} {a}", f'"{a}" {" ".join(sorted(words(title), key=len, reverse=True)[:3])}']
    seen: dict[str, dict] = {}
    for q in queries:
        for c in commons_candidates(q):
            seen.setdefault(c["url"], c)
        hit = pick(item, ours, list(seen.values()), "name", "artist")
        if hit:
            c, how = hit
            return {"src": "Wikimedia Commons", "title": c["name"], "by": c["artist"] or c["credit"],
                    "lic": c["lic"], "lic_url": c["lic_url"], "url": c["url"], "how": how}
    return None


# ---------- The Met ----------

MET = "https://collectionapi.metmuseum.org/public/collection/v1"


def from_met(item: dict, ours) -> dict | None:
    title, author = parse_name(item["f"])
    q = urllib.parse.urlencode({"q": title.replace("-", " "), "hasImages": "true", "isPublicDomain": "true", "limit": 20})
    ids = (getj(f"{MET}.1/search?{q}", pause=0.6).get("objectIDs") or [])[:12]
    if not ids:
        q = urllib.parse.urlencode({"q": title.replace("-", " "), "hasImages": "true"})
        ids = (getj(f"{MET}/search?{q}", pause=0.6).get("objectIDs") or [])[:12]
    cands = []
    for oid in ids:
        o = getj(f"{MET}/objects/{oid}", pause=0.6)
        if not o or not o.get("isPublicDomain"):
            continue
        cands.append({"name": o.get("title", ""), "artist": o.get("artistDisplayName", ""),
                      "thumb": o.get("primaryImageSmall"), "url": o.get("objectURL", "")})
        if slug(o.get("title", "")) == title:
            break
    hit = pick(item, ours, cands, "name", "artist")
    if hit:
        c, how = hit
        return {"src": "The Metropolitan Museum of Art", "title": c["name"], "by": c["artist"],
                "lic": "CC0 (Open Access)", "lic_url": "https://creativecommons.org/publicdomain/zero/1.0/",
                "url": c["url"], "how": how}
    return None


# ---------- National Gallery of Art ----------

NGA_INDEX: dict[str, list[dict]] = {}


def load_nga() -> None:
    if not NGA_DATA.exists():
        print("nga: no data, skipping")
        return
    objs = {r["objectid"]: r for r in csv.DictReader(open(NGA_DATA / "objects.csv", encoding="utf-8"))
            if r["classification"] == "Painting"}
    artists: dict[str, str] = {}
    for r in csv.DictReader(open(NGA_DATA / "objects_constituents.csv", encoding="utf-8")):
        if r.get("roletype") == "artist" and r["objectid"] in objs and r["objectid"] not in artists:
            artists[r["objectid"]] = r.get("constituentid", "")
    names = {r["constituentid"]: r.get("forwarddisplayname") or r.get("preferreddisplayname") or ""
             for r in csv.DictReader(open(NGA_DATA / "constituents.csv", encoding="utf-8"))}
    for r in csv.DictReader(open(NGA_DATA / "published_images.csv", encoding="utf-8")):
        o = objs.get(r["depictstmsobjectid"])
        if not o or r["viewtype"] != "primary" or r["openaccess"] != "1":
            continue
        artist = names.get(artists.get(o["objectid"], ""), "") or o.get("attribution", "")
        NGA_INDEX.setdefault(slug(o["title"]), []).append({
            "name": o["title"], "artist": artist, "thumb": f"{r['iiifurl']}/full/!400,400/0/default.jpg",
            "url": f"https://www.nga.gov/collection/art-object-page.{o['objectid']}.html"})
    print(f"nga: {sum(map(len, NGA_INDEX.values()))} open-access paintings indexed")


def from_nga(item: dict, ours) -> dict | None:
    title, _ = parse_name(item["f"])
    hit = pick(item, ours, NGA_INDEX.get(title, []), "name", "artist")
    if hit:
        c, how = hit
        return {"src": "National Gallery of Art, Washington", "title": c["name"], "by": c["artist"],
                "lic": "CC0 (Open Access)", "lic_url": "https://creativecommons.org/publicdomain/zero/1.0/",
                "url": c["url"], "how": how}
    return None


# ---------- SMK ----------

def from_smk(item: dict, ours) -> dict | None:
    title, _ = parse_name(item["f"])
    q = urllib.parse.urlencode({"keys": title.replace("-", " "), "rows": 20, "lang": "en",
                                "filters": "[has_image:true],[public_domain:true]"})
    cands = []
    for it in getj(f"https://api.smk.dk/api/v1/art/search/?{q}", pause=0.2).get("items") or []:
        iiif = it.get("image_iiif_id")
        for t in it.get("titles") or []:
            cands.append({"name": t.get("title", ""), "artist": ((it.get("production") or [{}])[0]).get("creator", ""),
                          "thumb": f"{iiif}/full/!400,400/0/default.jpg" if iiif else it.get("image_thumbnail"),
                          "url": f"https://open.smk.dk/artwork/image/{urllib.parse.quote(it.get('object_number', ''))}"})
    hit = pick(item, ours, cands, "name", "artist")
    if hit:
        c, how = hit
        return {"src": "SMK – National Gallery of Denmark", "title": c["name"], "by": c["artist"],
                "lic": "Public domain (CC0)", "lic_url": "https://creativecommons.org/publicdomain/zero/1.0/",
                "url": c["url"], "how": how}
    return None


# ---------- ESA/Hubble, ESA/Webb ----------

ESA_INDEX: dict[str, list[dict]] = {}
ESA_FEEDS = {"ESA/Hubble": ("https://esahubble.org/images/d2d/", "https://esahubble.org/images/"),
             "ESA/Webb": ("https://esawebb.org/images/d2d/", "https://esawebb.org/images/")}


def load_esa() -> None:
    for name, (feed, page) in ESA_FEEDS.items():
        url, n = feed, 0
        while url:
            d = getj(url)
            url = d.get("Next")
            for c in d.get("Collections", []):
                asset = (c.get("Assets") or [{}])[0]
                res = {r.get("ResourceType"): r.get("URL") for r in asset.get("Resources", [])}
                thumb = res.get("Thumbnail") or res.get("Screen")  # never "Large" (can be 40,000 px)
                ESA_INDEX.setdefault(slug(c.get("Title") or c.get("ID", "")), []).append({
                    "name": c.get("Title", ""), "artist": c.get("Creator") or name, "thumb": thumb,
                    "url": f"{page}{c.get('ID', '')}/", "src": name, "credit": c.get("Credit") or ""})
                n += 1
        print(f"esa: {name}: {n} images indexed")


def from_esa(item: dict, ours) -> dict | None:
    title, _ = parse_name(item["f"])
    hit = pick(item, ours, ESA_INDEX.get(title, []), "name", "artist")
    if hit:
        c, how = hit
        return {"src": c["src"], "title": c["name"], "by": strip_html(c["credit"]) or c["artist"],
                "lic": "CC BY 4.0", "lic_url": "https://creativecommons.org/licenses/by/4.0/",
                "url": c["url"], "how": how}
    return None


# ---------- NASA ----------

def from_nasa(item: dict, ours) -> dict | None:
    title, _ = parse_name(item["f"])
    q = urllib.parse.urlencode({"q": title.replace("-", " "), "media_type": "image", "page_size": 25})
    cands = []
    for it in (getj(f"https://images-api.nasa.gov/search?{q}").get("collection") or {}).get("items", []):
        d = it["data"][0]
        thumb = next((l["href"] for l in it.get("links", []) if l.get("render") == "image"), None)
        cands.append({"name": d.get("title") or d["nasa_id"], "artist": d.get("secondary_creator") or d.get("photographer") or "NASA",
                      "thumb": thumb, "url": f"https://images.nasa.gov/details/{urllib.parse.quote(d['nasa_id'])}",
                      "center": d.get("center", "")})
    hit = pick(item, ours, cands, "name", "artist")
    if hit:
        c, how = hit
        return {"src": "NASA Image and Video Library", "title": c["name"], "by": c["artist"],
                "lic": "Public domain (NASA)", "lic_url": "https://www.nasa.gov/nasa-brand-center/images-and-media/",
                "url": c["url"], "how": how}
    return None


# ---------- main ----------

# ---------- second pass ----------

def slug_full(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", re.sub(r"\(.*?\)", "", s.lower())).strip("-")


def similarity2(ours: list[float], url: str) -> float:
    """Like similarity(), but slides 16:9 windows of several sizes over the whole picture,
    because our crops follow the subject (often zoomed and off-centre)."""
    try:
        data = get(url, tries=2, limit=12_000_000)
        if not data:
            return -1.0
        img = Image.open(io.BytesIO(data))
        img.draft("L", (800, 800))
        img.load()
        img = img.convert("L")
        img.thumbnail((640, 640))
    except Exception:
        return -1.0
    w, h = img.size
    full_w = min(w, h * 16 // 9)
    best = -1.0
    tops: list = []

    def score(x: int, y: int, cw: int) -> float:
        ch = cw * 9 // 16
        x = max(0, min(w - cw, x)); y = max(0, min(h - ch, y))
        v = small_gray(img.crop((x, y, x + cw, y + ch)))
        return sum(a * b for a, b in zip(ours, v)) / len(v)

    def refine(best: float, at: tuple) -> tuple:
        step = max(4, at[2] // 12)
        while step >= 3:
            x, y, cw = at
            for dx, dy, dw in ((step, 0, 0), (-step, 0, 0), (0, step, 0), (0, -step, 0), (0, 0, step), (0, 0, -step),
                               (-step // 2, -step // 2, step), (step // 2, step // 2, -step)):
                nw = min(full_w, max(64, cw + dw))
                sc = score(x + dx, y + dy, nw)
                if sc > best:
                    best, at = sc, (max(0, min(w - nw, x + dx)), max(0, min(h - nw * 9 // 16, y + dy)), nw)
            if at == (x, y, cw):
                step //= 2
        return best, at

    for scale in (1.0, 0.9, 0.8, 0.7, 0.6, 0.5):
        cw = int(full_w * scale); ch = cw * 9 // 16
        if cw < 64 or ch < 36:
            continue
        steps_x = max(1, min(8, (w - cw) // max(1, cw // 10)))
        steps_y = max(1, min(8, (h - ch) // max(1, ch // 10)))
        for ix in range(steps_x + 1):
            for iy in range(steps_y + 1):
                x = (w - cw) * ix // max(1, steps_x); y = (h - ch) * iy // max(1, steps_y)
                tops.append((score(x, y, cw), (x, y, cw)))
    # Then home in around the five best windows.
    tops.sort(reverse=True)
    for best0, start in tops[:5]:
        b, a = refine(best0, start)
        if b > best:
            best = b
    return best


def pick2(item: dict, ours, cands: list[dict], title_key: str, artist_key: str) -> tuple[dict, str] | None:
    title, author = parse_name(item["f"])
    head = "-".join(title.split("-")[:-1]) if title.count("-") >= 3 else title  # last word may be cut off
    scored = []
    for c in cands:
        name = slug_full(c[title_key])
        t_match = name.startswith(head) or head in name or overlap(title, c[title_key]) >= 0.6
        art = slug_full(c[artist_key])
        a_match = bool(author) and bool(art) and (art.startswith(author[:15]) or author.startswith(art[:15]) or author in art)
        if not (t_match or a_match or overlap(title, c[title_key]) >= 0.4):
            continue
        scored.append((t_match, a_match, overlap(title, c[title_key]), c))
    scored.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
    for t_match, a_match, _, c in scored[:10]:
        sim = similarity2(ours, c["thumb"]) if ours and c.get("thumb") else -1.0
        if sim >= 0.9:
            return c, f"image {sim:.2f} (pass 2)"
        if sim >= 0.78 and (t_match or a_match):
            return c, f"image {sim:.2f} + {'title' if t_match else 'author'} (pass 2)"
        if t_match and a_match and (sim >= 0.6 or sim < 0):
            return c, f"title + author{f' + image {sim:.2f}' if sim >= 0 else ''} (pass 2)"
    return None


def commons_by_titles(titles: list[str]) -> list[dict]:
    if not titles:
        return []
    data = wiki({"action": "query", "titles": "|".join(titles[:40]), "prop": "imageinfo",
                 "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 640})
    out = []
    for p in (data.get("query") or {}).get("pages", []):
        if not p.get("imageinfo"):
            continue
        ii = p["imageinfo"][0]
        meta = ii.get("extmetadata") or {}
        val = lambda k: strip_html((meta.get(k) or {}).get("value", ""))
        out.append({"name": re.sub(r"\.[a-z]+$", "", p["title"].removeprefix("File:"), flags=re.I),
                    "artist": val("Artist"), "credit": val("Credit"), "lic": val("LicenseShortName"),
                    "lic_url": val("LicenseUrl"), "url": ii.get("descriptionurl", ""),
                    "thumb": ii.get("thumburl") or ii.get("url")})
    return out


def from_commons2(item: dict, ours) -> dict | None:
    title, author = parse_name(item["f"])
    ws = title.split("-")
    a = author.replace("-", " ")
    titles: list[str] = []
    # 1. Commons file names start with our title (ours is cut at 60 letters): prefix search.
    for n in sorted({len(ws), len(ws) - 1, min(len(ws), 6), min(len(ws), 4)}, reverse=True):
        if n < 2:
            continue
        data = wiki({"action": "query", "list": "prefixsearch", "pssearch": " ".join(ws[:n]),
                     "psnamespace": 6, "pslimit": 20})
        titles += [x["title"] for x in (data.get("query") or {}).get("prefixsearch", [])]
        if len(titles) >= 20:
            break
    seen = {c["url"]: c for c in commons_by_titles(list(dict.fromkeys(titles)))}
    hit = pick2(item, ours, list(seen.values()), "name", "artist")
    # 2. Full-text: author plus the title's longest words, then the title without its last word.
    if not hit:
        key = " ".join(sorted(words(title), key=len, reverse=True)[:4])
        for q in ([f'"{a}" {key}', f"{a} {' '.join(ws[:-1])}"] if a else []) + [" ".join(ws[:-1]) or title]:
            for c in commons_candidates(q, n=30):
                seen.setdefault(c["url"], c)
            hit = pick2(item, ours, list(seen.values()), "name", "artist")
            if hit:
                break
    if hit:
        c, how = hit
        return {"src": "Wikimedia Commons", "title": c["name"], "by": c["artist"] or c["credit"],
                "lic": c["lic"], "lic_url": c["lic_url"], "url": c["url"], "how": how}
    return None


def from_smk2(item: dict, ours) -> dict | None:
    """SMK by artist (our English titles often differ from SMK's)."""
    _, author = parse_name(item["f"])
    if not author:
        return None
    q = urllib.parse.urlencode({"keys": author.replace("-", " "), "rows": 100, "lang": "en",
                                "filters": "[has_image:true],[public_domain:true]"})
    cands = []
    for it in getj(f"https://api.smk.dk/api/v1/art/search/?{q}", pause=0.2).get("items") or []:
        iiif = it.get("image_iiif_id")
        name = " / ".join(t.get("title", "") for t in it.get("titles") or [])
        cands.append({"name": name, "artist": ((it.get("production") or [{}])[0]).get("creator", ""),
                      "thumb": f"{iiif}/full/!640,640/0/default.jpg" if iiif else it.get("image_thumbnail"),
                      "url": f"https://open.smk.dk/artwork/image/{urllib.parse.quote(it.get('object_number', ''))}"})
    # Same artist: compare pictures with every work that has some title overlap first, then all.
    hit = pick2(item, ours, cands, "name", "artist")
    if hit:
        c, how = hit
        return {"src": "SMK – National Gallery of Denmark", "title": c["name"], "by": c["artist"],
                "lic": "Public domain (CC0)", "lic_url": "https://creativecommons.org/publicdomain/zero/1.0/",
                "url": c["url"], "how": how}
    return None


def resolve2(item: dict) -> dict | None:
    if time.time() > DEADLINE:
        return None
    ours = our_pixels(item["f"])
    c = item["c"]
    order = {"art": [from_smk2, from_commons2, from_nga, from_met],
             "space": [from_commons2, from_esa, from_nasa]}.get(c, [from_commons2, from_nasa])
    for fn in order:
        try:
            r = fn(item, ours)
        except Exception as e:
            print(f"  ! {fn.__name__} {item['f']}: {e}")
            r = None
        if r:
            return r
    return None


def resolve(item: dict) -> dict | None:
    if time.time() > DEADLINE:
        return None
    ours = our_pixels(item["f"])
    c = item["c"]
    if c == "art":
        order = [from_nga, from_met, from_smk, from_commons]
    elif c == "space":
        order = [from_esa, from_nasa, from_commons]
    else:
        order = [from_commons, from_nasa]
    for fn in order:
        try:
            r = fn(item, ours)
        except Exception as e:
            print(f"  ! {fn.__name__} {item['f']}: {e}")
            r = None
        if r:
            return r
    return None


# Author names only: Commons "author" fields sometimes carry whole notes with e-mail addresses,
# websites or camera details. The licences need the name, nothing more.
BY_OVERRIDES = {
    "wallpapers/mountains/malojapass-bohringer--feel-free-to-use-my.jpg": "Böhringer Friedrich",
}
GENERIC_SLUGS = {"feel-free-to-use-my", "unknown", "own-work"}


def clean_by(by: str, f: str = "") -> str:
    if f in BY_OVERRIDES:
        return BY_OVERRIDES[f]
    t = re.sub(r"\S+@\S+\.\w+", "", by or "")                       # e-mail addresses
    t = re.sub(r"(https?://|www\.|unsplash\.com/)\S*", "", t)          # links
    t = re.sub(r"\(\s*(talk|user:[^)]*)?\s*\)", "", t, flags=re.I)     # "( )", "( talk )", "(user:x)"
    m = re.search(r"(?:taken|realized|photographed|photo) by ([^.;(]+?)(?:\s+by using|\s*[.;(]|$)", t, re.I)
    if m:
        t = m.group(1)
    t = re.split(r"\s+NOTE:|\s+Camera location|\s*\(If |\s+Feel free|;|\s+–\s+Creator|\s+Born |\s+Details |\s+Derivative file|\s*\(", t)[0]
    # "photo: A derivative work: B" -> A;  "B  Original.jpg : A" -> A (credit the photographer)
    m = re.match(r"photo:\s*(.+?)\s+derivative work", t, re.I) or re.search(r"\.(?:jpe?g|png|tiff?)\s*:\s*(.+)$", t, re.I)
    if m:
        t = m.group(1)
    t = re.sub(r"^derivative work:\s*", "", t, flags=re.I).strip(" .,:-")
    _, author = parse_name(f) if f else ("", "")
    if (not t or len(t) > 60) and author and author not in GENERIC_SLUGS:
        t = author.replace("-", " ").title()
    return t[:60].rsplit(" ", 1)[0] if len(t) > 60 else t


def write_page(items: list[dict], credits: dict) -> None:
    names = {c["id"]: c["name"] for c in json.load(open("manifest.json"))["collections"]}
    lines = ["# Credits", "",
             "Every wallpaper in MV Walls comes from a free or public-domain source. Thank you to all the",
             "photographers, astronauts, scientists, museums and painters below.", "",
             "Photos are cropped to 16:9 and resized for TVs; that's the only change. Licences and",
             "links point to each original.", ""]
    by_c: dict[str, list[dict]] = {}
    for it in items:
        by_c.setdefault(it["c"], []).append(it)
    for cid in sorted(by_c, key=lambda c: names.get(c, c)):
        rows = [it for it in by_c[cid] if it["f"] in credits]
        if not rows:
            continue
        lines += [f"## {names.get(cid, cid.title())}", "", "| Wallpaper | By | Source | Licence |", "|---|---|---|---|"]
        for it in sorted(rows, key=lambda i: i["t"].lower()):
            cr = credits[it["f"]]
            esc = lambda s: (s or "").replace("|", "\\|")
            lic = f"[{esc(cr['lic'])}]({cr['lic_url']})" if cr.get("lic_url") else esc(cr.get("lic"))
            lines.append(f"| [{esc(it['t'])}]({it['f'].replace(' ', '%20')}) | {esc(cr.get('by'))[:80]} | "
                         f"[{esc(cr['src'])}]({cr['url']}) | {lic} |")
        lines.append("")
    Path("CREDITS.md").write_text("\n".join(lines))


def main() -> int:
    items = json.load(open("manifest.json"))["items"]
    path = DATA / "credits.json"
    credits: dict = json.loads(path.read_text()) if path.exists() and not RECHECK else {}
    live = {it["f"] for it in items}
    credits = {f: v for f, v in credits.items() if f in live}  # drop deleted photos
    tried_path = DATA / "credits-tried.json"  # looked up without success (skipped unless RECHECK)
    tried: set = set(json.loads(tried_path.read_text())) if tried_path.exists() and not RECHECK else set()
    tried &= live
    tried2_path = DATA / "credits-tried2.json"
    tried2: set = (set(json.loads(tried2_path.read_text())) if tried2_path.exists() else set()) & live
    if SECOND:
        todo = [it for it in items if it["f"] not in credits and it["f"] not in tried2]
    else:
        todo = [it for it in items if it["f"] not in credits and it["f"] not in tried]
    print(f"{len(items)} photos, {len(todo)} to look up")
    if any(it["c"] == "art" for it in todo):
        load_nga()
    if any(it["c"] == "space" for it in todo):
        load_esa()
    done = 0

    def run(it):
        nonlocal done
        if time.time() > DEADLINE:
            return  # out of time: left for the next pass
        r = resolve2(it) if SECOND else resolve(it)
        with LOCK:
            if not r:
                (tried2 if SECOND else tried).add(it["f"])
            done += 1
            if r:
                r["by"] = clean_by(r.get("by", ""), it["f"])
                credits[it["f"]] = r
            print(f"{done:5}/{len(todo)} {'OK ' if r else '-- '} {it['f']}" + (f"  <- {r['src']} ({r['how']})" if r else ""))
            if done % 100 == 0:
                path.write_text(json.dumps(credits, indent=0, ensure_ascii=False, sort_keys=True))

    # Art (Met) must go slowly; the rest can share a few threads.
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(run, [it for it in todo if it["c"] != "art"]))
    for it in [it for it in todo if it["c"] == "art"]:
        run(it)

    path.write_text(json.dumps(credits, indent=0, ensure_ascii=False, sort_keys=True))
    tried_path.write_text(json.dumps(sorted(tried), indent=0))
    if SECOND:
        tried2_path.write_text(json.dumps(sorted(tried2), indent=0))
    left = sum(1 for it in items if it["f"] not in credits and it["f"] not in (tried2 if SECOND else tried))
    Path(".credits-left").write_text(str(left))
    write_page(items, credits)
    missing = sorted(it["f"] for it in items if it["f"] not in credits)
    (DATA / "credits-unresolved.txt").write_text("\n".join(missing) + ("\n" if missing else ""))
    print(f"\nresolved {len(items) - len(missing)} of {len(items)}; unresolved {len(missing)}; still to look up {left}")
    summ = os.environ.get("GITHUB_STEP_SUMMARY")
    if summ:
        with open(summ, "a") as fh:
            fh.write(f"### Credits\nResolved **{len(items) - len(missing)}** of {len(items)}. "
                     f"Unresolved: **{len(missing)}** (see credits-unresolved.txt).\n")
    return 0


def merge(saved: str) -> int:
    """After a clash with another run's save: combine our results (in `saved`) with what's on main now."""
    ours = Path(saved)
    load = lambda p, d: json.loads(p.read_text()) if p.exists() else d
    credits = {**load(DATA / "credits.json", {}), **load(ours / "credits.json", {})}
    items = json.load(open("manifest.json"))["items"]
    live = {it["f"] for it in items}
    credits = {f: v for f, v in credits.items() if f in live}
    tried = (set(load(DATA / "credits-tried.json", [])) | set(load(ours / "credits-tried.json", []))) & live
    tried -= set(credits)
    tried2 = (set(load(DATA / "credits-tried2.json", [])) | set(load(ours / "credits-tried2.json", []))) & live
    tried2 -= set(credits)
    if tried2:
        (DATA / "credits-tried2.json").write_text(json.dumps(sorted(tried2), indent=0))
    (DATA / "credits.json").write_text(json.dumps(credits, indent=0, ensure_ascii=False, sort_keys=True))
    (DATA / "credits-tried.json").write_text(json.dumps(sorted(tried), indent=0))
    missing = sorted(f for f in live if f not in credits)
    (DATA / "credits-unresolved.txt").write_text("\n".join(missing) + ("\n" if missing else ""))
    write_page(items, credits)
    print(f"merged: {len(credits)} resolved, {len(missing)} unresolved")
    return 0


if __name__ == "__main__":
    sys.exit(merge(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[1] == "--merge" else main())
