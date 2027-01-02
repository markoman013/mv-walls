#!/usr/bin/env python3
"""Optimize wallpapers and rebuild manifest.json.

For every image in wallpapers/<collection>/:
  * converts PNG/WebP/HEIC-free formats to JPEG,
  * scales down anything wider than MAX_WIDTH (keeps aspect ratio),
  * re-compresses files larger than MAX_BYTES,
  * strips metadata and gives the file a clean, URL-safe name.
Files that already meet all of that are left untouched, so running the
script again never re-compresses an image twice.

File name convention (author and tags are optional):
    <title>--<author>~<tag>~<tag>.jpg
    e.g. snowy-alps--jane-doe~winter.jpg
A photo lives in one folder (its main collection); each ~tag adds it to
another collection too (e.g. ~winter, ~spring, ~summer, ~fall), without
storing the file twice.

Then it writes manifest.json, which the MV Wallpapers Plugin reads.

Storage: full photos live only on Cloudflare R2. In git, each wallpapers/<collection>/<file>.jpg
is a small preview (the thumbnail) that remembers, in its JPEG comment, the full photo's size and
where it sits on R2. A full-size photo pushed to wallpapers/ is optimized, uploaded to R2 and
replaced by its preview. Moving, renaming or deleting a preview (in git or from the admin app)
moves or deletes the full photo on R2 on the next run; deleted photos wait 30 days in R2's
deleted/ folder before they're gone for good.
"""
from __future__ import annotations

import json
import os
import shlex
import re
import subprocess
import time
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = None  # big panoramas are fine

ROOT = Path(__file__).resolve().parent.parent
WALLS = ROOT / "wallpapers"
MANIFEST = ROOT / "manifest.json"
THUMB_WIDTH = 480
REPO = os.environ.get("GITHUB_REPOSITORY", "markoman013/mv-walls")
BRANCH = os.environ.get("WALLPAPER_BRANCH", "main")

MAX_WIDTH = 3840
MAX_BYTES = 3_500_000
JPEG_QUALITY = 90
LOW_RES_WIDTH = 1920
# Hard floor: photos whose visible part on a 16:9 TV (after centre crop) is
# less than this many pixels tall are deleted automatically.
MIN_VISIBLE_HEIGHT = 1080
# No upscaling: on a TV, any clean photo 1080p or larger looks the same (Google TV draws its
# home screen at 1080p), so photos keep their real size and stay small.
EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".gif"}

# Display names for the collection folders. New folders work automatically
# (their name is title-cased); add them here only to customise the label.
COLLECTION_NAMES = {
    "architecture": "Architecture",
    "landscapes": "Landscapes",
    "sea": "Sea",
    "mountains": "Mountains",
    "space": "Space",
    "animals": "Animals",
    "art": "Art",
    "spring": "Spring",
    "summer": "Summer",
    "fall": "Fall",
    "winter": "Winter",
}


# Seasonal collections: a photo tagged with a season only shows while at
# least one of its seasons is switched on in the plugin.
SEASONS = {"spring", "summer", "fall", "winter"}


def slugify(text: str) -> str:
    base, *tags = text.split("~")
    tags = [slugify_part(t) for t in tags]
    tags = sorted({t for t in tags if t and "--" not in t})
    return "~".join([slugify_part(base) or "wallpaper", *tags])


def slugify_part(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = text.lower().replace("&", " and ")
    # keep the "--" author separator, collapse everything else to single dashes
    parts = [re.sub(r"[^a-z0-9]+", "-", p).strip("-") for p in text.split("--")]
    parts = [p for p in parts if p]
    return "--".join(parts[:2])


def unique_path(folder: Path, stem: str, current: Path | None) -> Path:
    candidate = folder / f"{stem}.jpg"
    n = 2
    while candidate.exists() and candidate != current:
        candidate = folder / f"{stem}-{n}.jpg"
        n += 1
    return candidate


def needs_work(path: Path, img: Image.Image) -> bool:
    if path.suffix != ".jpg":
        return True
    if path.stem != slugify(path.stem):
        return True
    if img.width > MAX_WIDTH or path.stat().st_size > MAX_BYTES:
        return True
    if img.info.get("exif") or img.mode != "RGB":
        return True
    if not is_16_9(img.width, img.height):
        return True
    return False


def is_16_9(w: int, h: int) -> bool:
    """16:9 give or take 2 px of rounding."""
    return abs(w - h * 16 / 9) <= 2


def optimize(path: Path) -> tuple[Path, int, int, bool]:
    with Image.open(path) as src:
        src.load()
        if not needs_work(path, src):
            return path, src.width, src.height, False
        img = ImageOps.exif_transpose(src)
        if img.mode not in ("RGB",):
            if img.mode in ("RGBA", "LA", "P"):
                img = img.convert("RGBA")
                bg = Image.new("RGB", img.size, (0, 0, 0))
                bg.paste(img, mask=img.split()[-1])
                img = bg
            else:
                img = img.convert("RGB")
        # Every photo is cropped to 16:9: exactly what the TV shows, so the size on GitHub is
        # the size on screen. Sideways it's centred; up and down only a quarter of the cut comes
        # off the top, so mountain tops, heads and rooftops stay (more of the lake/street goes).
        if not is_16_9(img.width, img.height):
            ch = min(img.height, img.width * 9 // 16)
            cw = ch * 16 // 9
            left, top = (img.width - cw) // 2, (img.height - ch) // 4
            img = img.crop((left, top, left + cw, top + ch))
        if img.width > MAX_WIDTH:
            h = round(img.height * MAX_WIDTH / img.width)
            img = img.resize((MAX_WIDTH, h), Image.LANCZOS)

    target = unique_path(path.parent, slugify(path.stem), path)
    tmp = target.with_suffix(".tmp.jpg")
    quality = JPEG_QUALITY
    while True:
        img.save(tmp, "JPEG", quality=quality, optimize=True, progressive=True)
        if tmp.stat().st_size <= MAX_BYTES or quality <= 75:
            break
        quality -= 5
    if path != target and path.exists():
        path.unlink()
    tmp.replace(target)
    return target, img.width, img.height, True


def split_stem(stem: str) -> tuple[str, list[str]]:
    base, *tags = stem.split("~")
    return base, tags


def added_times() -> dict[str, int]:
    """When each wallpaper first entered the repo (renames/moves keep their date)."""
    try:
        log = subprocess.run(
            ["git", "log", "--reverse", "-M", "--name-status", "--format=@%at", "--", "wallpapers"],
            cwd=ROOT, capture_output=True, text=True, check=True,
        ).stdout
    except Exception:
        return {}
    added: dict[str, int] = {}
    when = 0
    for line in log.splitlines():
        if line.startswith("@"):
            when = int(line[1:])
        elif line.startswith("A\t"):
            added.setdefault(line.split("\t")[1], when)
        elif line.startswith("R"):
            _, old, new = line.split("\t")
            added[new] = added.get(old, when)
    return added


# Photos are served from Cloudflare R2 (synced by the "Sync photos to Cloudflare R2" workflow).
# If R2 doesn't answer for an older photo, the manifest falls back to GitHub so TVs keep working.
R2_BASE = os.environ.get("R2_PUBLIC", "https://pub-ec7faac8de1c4186a9a264e11d0c3701.r2.dev/")
# Where the public app sends "Suggest changes" (Cloudflare Worker); empty = suggestions closed.
SUGGEST_URL = os.environ.get("SUGGEST_URL", "https://mv-walls-worker.mvwalls.workers.dev/")


def media_base(items: list[dict]) -> str:
    github = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/"
    if not R2_BASE or not items:
        return github
    import urllib.parse
    import urllib.request
    # The oldest photo: certainly synced already (new ones may still be uploading).
    probe = min(items, key=lambda i: i.get("d", 0))["f"]
    try:
        req = urllib.request.Request(R2_BASE + urllib.parse.quote(probe), method="HEAD",
                                     headers={"User-Agent": "mv-walls"})
        with urllib.request.urlopen(req, timeout=30) as r:
            if r.status == 200:
                print(f"R2 ok ({probe}): photos served from R2")
                return R2_BASE
    except Exception as e:
        print(f"::warning::R2 check failed ({e}); manifest keeps GitHub links")
    return github


# Thumbnails come from their own R2 bucket (photo loads on the stats page then count only wallpapers).
THUMBS_BASE = os.environ.get("R2_THUMBS_PUBLIC", "https://pub-7c2eb2315b9f48d9adfe9204df53bb9a.r2.dev/")


def thumbs_base(items: list[dict]) -> str:
    """The thumbnails bucket if it answers, else the same address as the photos."""
    fallback = media_base(items)
    if not THUMBS_BASE or not items:
        return fallback
    import urllib.parse
    import urllib.request
    probe = "thumbs/" + min(items, key=lambda i: i.get("d", 0))["f"].removeprefix("wallpapers/")
    try:
        req = urllib.request.Request(THUMBS_BASE + urllib.parse.quote(probe), method="HEAD", headers={"User-Agent": "mv-walls"})
        with urllib.request.urlopen(req, timeout=30) as r:
            if r.status == 200:
                return THUMBS_BASE
    except Exception as e:
        print(f"::warning::Thumbnail bucket check failed ({e}); using the photo address")
    return fallback


def base_name(rel: str) -> str:
    """'wallpapers/sea/foo~summer.jpg' -> 'foo' (same photo after a move or tag edit)."""
    return rel.rsplit("/", 1)[-1].rsplit(".", 1)[0].split("~")[0]


def previous_dates() -> tuple[dict[str, int], dict[str, int]]:
    """Dates from the last manifest, so they survive a history clean-up (by path, then base name)."""
    try:
        old = json.loads((ROOT / "manifest.json").read_text())
    except Exception:
        return {}, {}
    by_path: dict[str, int] = {}
    by_base: dict[str, int] = {}
    for it in old.get("items", []):
        if "f" in it and "d" in it:
            by_path[it["f"]] = it["d"]
            by_base.setdefault(base_name(it["f"]), it["d"])
    return by_path, by_base


# ---- R2: the only home of the full photos ----------------------------------------------------
BUCKET = os.environ.get("R2_BUCKET", "mv-walls")
R2_ENDPOINT = os.environ.get("R2_ENDPOINT", "")
STOP_BYTES = int(float(os.environ.get("STOP_GB", "9")) * 1024**3)
TRASH_DAYS = 30
TAG = "mvw"  # JPEG comment of a preview: "mvw r2=<key> w=<w> h=<h> s=<bytes>"


def aws(*args: str, capture: bool = False, env: dict | None = None, endpoint: str = "") -> str:
    endpoint = endpoint or R2_ENDPOINT
    if not endpoint:
        raise RuntimeError("R2_ENDPOINT is not set (R2 secrets missing)")
    cmd = ["aws", "s3", *args, "--endpoint-url", endpoint] + ([] if args[0] == "ls" else ["--only-show-errors"])
    out = subprocess.run(cmd, capture_output=True, text=True, env={**os.environ, **env} if env else None)
    if out.returncode:
        raise RuntimeError(f"{shlex.join(cmd[:4])}: {out.stderr.strip()[:300]}")
    return out.stdout


def r2_listing() -> dict[str, tuple[int, str]]:
    """key -> (bytes, 'YYYY-MM-DD') for everything in the bucket (one listing)."""
    found = {}
    for line in aws("ls", f"s3://{BUCKET}/", "--recursive", capture=True).splitlines():
        parts = line.split(None, 3)
        if len(parts) == 4 and parts[2].isdigit():
            found[parts[3]] = (int(parts[2]), parts[0])
    return found


BACKUP_RESERVE = 1024**3  # assumed size of mv-backups when its key isn't available here


def bucket_bytes(bucket: str, env: dict | None = None, endpoint: str = "") -> int:
    out = aws("ls", f"s3://{bucket}/", "--recursive", "--summarize", capture=True, env=env, endpoint=endpoint)
    m = re.search(r"Total Size:\s*(\d+)", out)
    return int(m.group(1)) if m else 0


def other_storage(r2: dict) -> tuple[int, str]:
    """Everything else on the account's free 10 GB: previews, R2 deleted/, the thumbnail bucket
    and the private backups bucket (mv-backups, read with its own key)."""
    other = sum(b for k, (b, _) in r2.items() if not k.startswith("wallpapers/"))
    notes = []
    try:
        other += bucket_bytes("mv-walls-thumbs")
    except RuntimeError as e:
        notes.append(f"thumbnail bucket not counted ({e})")
    key, secret, ep = (os.environ.get(k, "") for k in ("BACKUP_R2_ACCESS_KEY_ID", "BACKUP_R2_SECRET_ACCESS_KEY", "BACKUP_R2_ENDPOINT"))
    if key and secret and ep:
        try:
            other += bucket_bytes("mv-backups", env={"AWS_ACCESS_KEY_ID": key, "AWS_SECRET_ACCESS_KEY": secret}, endpoint=ep)
        except RuntimeError as e:
            other += BACKUP_RESERVE
            notes.append(f"backups couldn't be read, counted as 1 GB ({e})")
    else:
        other += BACKUP_RESERVE
        notes.append("backups counted as 1 GB (BACKUP_R2_* secrets not set in this repo)")
    return other, "; ".join(notes)


def read_tag(path: Path) -> dict | None:
    """The preview's comment as a dict, or None for a full-size photo."""
    try:
        with Image.open(path) as im:
            raw = im.info.get("comment", b"")
            if max(im.size) > THUMB_WIDTH:
                return None
    except Exception:
        return None
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
    if not text.startswith(TAG + " "):
        return None
    tag = dict(kv.split("=", 1) for kv in text[len(TAG) + 1:].split() if "=" in kv)
    try:
        return {"r2": tag["r2"], "w": int(tag["w"]), "h": int(tag["h"]), "s": int(tag["s"])}
    except (KeyError, ValueError):
        return None


def write_preview(src: Path, dest: Path, tag: dict) -> None:
    """Replace dest with a small JPEG preview of src that carries the tag."""
    with Image.open(src) as im:
        im.draft("RGB", (THUMB_WIDTH * 2, THUMB_WIDTH * 2))
        im = im.convert("RGB")
        im.thumbnail((THUMB_WIDTH, THUMB_WIDTH))
        comment = f"{TAG} r2={tag['r2']} w={tag['w']} h={tag['h']} s={tag['s']}"
        tmp = dest.with_suffix(".tmp.jpg")
        im.save(tmp, "JPEG", quality=72, optimize=True, progressive=True, comment=comment.encode())
    tmp.replace(dest)


def retag(path: Path, tag: dict) -> None:
    """Same preview pixels, new tag (after a move)."""
    write_preview(path, path, tag)


def title_and_author(stem: str) -> tuple[str, str | None]:
    title, _, author = split_stem(stem)[0].partition("--")
    title = re.sub(r"-\d+$", "", title) if title else title
    pretty = lambda s: " ".join(w.capitalize() for w in s.split("-") if w)
    return pretty(title) or "Wallpaper", (pretty(author) or None)


def main() -> int:
    items, collections, changed, low_res = [], [], 0, []
    added = added_times()
    old_path, old_base = previous_dates()
    now = int(time.time())
    tag_counts: dict[str, int] = {}
    removed: list[str] = []
    r2 = r2_listing()
    photos = sum(b for k, (b, _) in r2.items() if k.startswith("wallpapers/"))
    other, other_note = other_storage(r2)
    if other_note:
        print(f"::warning::{other_note}")
    stored = photos + other  # the 9 GB stop line counts the whole account, not just the photos
    uploaded, moved = [], []
    for folder in sorted(p for p in WALLS.iterdir() if p.is_dir()):
        cid = folder.name
        count = 0
        for path in sorted(folder.iterdir()):
            if path.suffix.lower() not in EXTS or ".tmp." in path.name:
                continue
            if path.suffix != path.suffix.lower() or path.suffix == ".jpeg":
                # normalise extension first so needs_work() sees the real state
                fixed = path.with_suffix(".jpg" if path.suffix.lower() in (".jpg", ".jpeg") else path.suffix.lower())
                if fixed != path and not fixed.exists():
                    path = path.rename(fixed)
            tag = read_tag(path)
            if tag is None:
                # A new full-size photo: optimize, upload to R2, keep only the preview in git.
                try:
                    path, w, h, did = optimize(path)
                except Exception as exc:  # broken / unsupported file
                    print(f"::warning file={path.relative_to(ROOT)}::could not read image ({exc})")
                    continue
                visible_h = min(h, w * 9 // 16)
                if visible_h < MIN_VISIBLE_HEIGHT:
                    print(f"::warning file={path.relative_to(ROOT)}::deleted, only {visible_h}px tall on a 16:9 TV (minimum {MIN_VISIBLE_HEIGHT})")
                    removed.append(f"{path.relative_to(ROOT)} ({visible_h}px tall)")
                    path.unlink()
                    continue
                changed += did
                key = path.relative_to(ROOT).as_posix()
                size = path.stat().st_size
                if r2.get(key, (None,))[0] != size:
                    if stored + size > STOP_BYTES:
                        print(f"::error file={key}::R2 (whole account) is at {stored / 1024**3:.2f} GB, the {STOP_BYTES / 1024**3:.0f} GB stop line. Not uploaded; it stays in git until there's room.")
                        continue
                    aws("cp", str(path), f"s3://{BUCKET}/{key}", "--content-type", "image/jpeg",
                        "--cache-control", "public, max-age=31536000, immutable")
                    stored += size - r2.get(key, (0,))[0]
                    r2[key] = (size, "")
                    uploaded.append(key)
                tag = {"r2": key, "w": w, "h": h, "s": size}
                write_preview(path, path, tag)
            w, h = tag["w"], tag["h"]
            key = path.relative_to(ROOT).as_posix()
            if tag["r2"] != key:
                # Moved or renamed (folder, title or tags): the full photo follows on R2.
                if r2.get(key, (None,))[0] != tag["s"]:
                    if tag["r2"] not in r2:
                        print(f"::warning file={key}::full photo {tag['r2']} not found on R2")
                    else:
                        aws("cp", f"s3://{BUCKET}/{tag['r2']}", f"s3://{BUCKET}/{key}")
                        r2[key] = (tag["s"], "")
                tag = dict(tag, r2=key)
                retag(path, tag)
                moved.append(key)
            title, author = title_and_author(path.stem)
            tags = [t for t in split_stem(path.stem)[1] if t != cid]
            rel = path.relative_to(ROOT).as_posix()
            entry = {"c": cid, "f": rel, "t": title, "w": w, "h": h, "s": tag["s"],
                     "d": old_path.get(rel) or old_base.get(base_name(rel)) or added.get(rel, now)}
            if author:
                entry["a"] = author
            if tags:
                entry["tags"] = tags
                for tag in tags:
                    tag_counts[tag] = tag_counts.get(tag, 0) + 1
            items.append(entry)
            if w < LOW_RES_WIDTH:
                low_res.append(f"{rel} ({w}x{h})")
            count += 1
        collections.append({"id": cid, "count": count})

    # A collection = a folder and/or a ~tag. Counts include tagged photos.
    by_id = {c["id"]: c for c in collections}
    for tag, n in tag_counts.items():
        by_id.setdefault(tag, {"id": tag, "count": 0})["count"] += n
    order = list(COLLECTION_NAMES)
    collections = sorted(by_id.values(), key=lambda c: (order.index(c["id"]) if c["id"] in order else len(order), c["id"]))
    for c in collections:
        c["name"] = COLLECTION_NAMES.get(c["id"], c["id"].replace("-", " ").title())
        if c["id"] in SEASONS:
            c["season"] = True

    # Full photos no longer in the library go to R2's deleted/ folder (30 days, then gone).
    live = {i["f"] for i in items}
    orphans = [k for k in r2 if k.startswith("wallpapers/") and k not in live]
    trashed = []
    if orphans and len(orphans) > max(30, len(live) * 0.3):
        print(f"::error::{len(orphans)} photos on R2 are missing from the library - too many to be a normal delete. Nothing removed; check the repo.")
    else:
        for k in orphans:
            aws("mv", f"s3://{BUCKET}/{k}", f"s3://{BUCKET}/deleted/{k.removeprefix('wallpapers/')}")
            trashed.append(k)
    cutoff = datetime.fromtimestamp(now - TRASH_DAYS * 86400, timezone.utc).strftime("%Y-%m-%d")
    for k, (_, day) in r2.items():
        if k.startswith("deleted/") and day and day < cutoff:
            aws("rm", f"s3://{BUCKET}/{k}")

    # Credits (from the Build credits workflow): source and licence per photo, shown in the app.
    credits_file = ROOT / ".github" / "credits" / "credits.json"
    credits = json.loads(credits_file.read_text()) if credits_file.exists() else {}
    for it in items:
        cr = credits.get(it["f"])
        if cr:
            it["src"] = cr.get("src", "")
            if cr.get("lic"):
                it["lic"] = cr["lic"]

    manifest = {
        "version": 1,
        "updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "base": media_base(items),
        "page": f"https://github.com/{REPO}/blob/{BRANCH}/",
        "thumbs": thumbs_base(items),
        "suggest": SUGGEST_URL,
        # Bytes on the R2 account besides the full photos (previews, thumbnails, deleted/, backups),
        # rounded to 10 MB so the manifest doesn't change on every small backup.
        "other": round(other / 10_000_000) * 10_000_000,
        "collections": collections,
        "items": items,
    }
    old = json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {}
    if {k: v for k, v in old.items() if k != "updated"} != {k: v for k, v in manifest.items() if k != "updated"}:
        MANIFEST.write_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n")
        print("manifest.json updated")
    else:
        print("manifest.json unchanged")

    summary = [f"**{len(items)} wallpapers** in {len(collections)} collections; {changed} optimized this run.", ""]
    summary += [f"- {c['name']}: {c['count']}" for c in collections]
    summary += ["", f"R2 account: {stored / 1024**3:.2f} GB of 10 GB free ({(stored - other) / 1024**3:.2f} GB full photos, "
                f"{other / 1024**3:.2f} GB previews, thumbnails, deleted/ and backups; stop line {STOP_BYTES / 1024**3:.0f} GB); "
                f"{len(uploaded)} uploaded, {len(moved)} moved, {len(trashed)} moved to deleted/ this run."]
    if removed:
        summary += ["", f"Deleted, below {MIN_VISIBLE_HEIGHT}px tall:"] + [f"- {x}" for x in removed]
    if low_res:
        summary += ["", f"Below {LOW_RES_WIDTH}px wide (may look soft on a 4K TV):"] + [f"- {x}" for x in low_res]
    text = "\n".join(summary)
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as fh:
            fh.write(text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
