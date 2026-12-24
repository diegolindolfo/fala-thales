import json
import os
import re
import urllib.parse
import urllib.request
from io import BytesIO
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
CATALOG_SRC = ROOT / "scripts" / "catalog_source.json"
OUT_DIR = ROOT / "public" / "emojis"
OUT_DIR.mkdir(parents=True, exist_ok=True)

CDN_BASE = "https://cdn.jsdelivr.net/gh/microsoft/fluentui-emoji@main/assets"
API_BASE = "https://api.github.com/repos/microsoft/fluentui-emoji/contents/assets"


def slug_from_folder(folder: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", folder.lower()).strip("_")


def key_from_folder(folder: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", folder.lower()).strip("-")


def try_fetch(url: str) -> bytes | None:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "fala-thales-builder"})
        with urllib.request.urlopen(req, timeout=20) as r:
            if r.status == 200:
                return r.read()
    except Exception:
        return None
    return None


def fetch_emoji_png(folder: str) -> bytes:
    quoted = urllib.parse.quote(folder, safe="")
    slug = slug_from_folder(folder)

    candidates = [
        f"{CDN_BASE}/{quoted}/3D/{slug}_3d.png",
        f"{CDN_BASE}/{quoted}/Default/3D/{slug}_3d_default.png",
        f"{CDN_BASE}/{quoted}/Default/3D/{slug}_3d.png",
    ]
    for url in candidates:
        data = try_fetch(url)
        if data:
            return data

    # Fallback: query GitHub API for exact 3D asset filename
    for sub in ["3D", "Default/3D"]:
        api_url = f"{API_BASE}/{quoted}/{sub}"
        raw = try_fetch(api_url)
        if raw:
            items = json.loads(raw.decode())
            pngs = [x for x in items if isinstance(x, dict) and x.get("name", "").endswith(".png")]
            if pngs:
                dl = pngs[0].get("download_url")
                if dl:
                    data = try_fetch(dl)
                    if data:
                        return data

    raise RuntimeError(f"Could not locate 3D emoji PNG for folder: {folder!r}")


def main():
    catalog = json.loads(CATALOG_SRC.read_text(encoding="utf-8"))
    folders = set()
    for cat in catalog["categories"]:
        if cat.get("iconFolder"):
            folders.add(cat["iconFolder"])
    for item in catalog["items"]:
        folders.add(item["emojiFolder"])

    folders = sorted(folders)
    print(f"Unique Fluent 3D emoji folders to fetch: {len(folders)}")

    failed = []
    saved = 0
    for folder in folders:
        key = key_from_folder(folder)
        out_path = OUT_DIR / f"{key}.webp"
        if out_path.exists() and out_path.stat().st_size > 1000:
            saved += 1
            continue
        try:
            data = fetch_emoji_png(folder)
            im = Image.open(BytesIO(data)).convert("RGBA")
            im = im.resize((256, 256), Image.Resampling.LANCZOS)
            im.save(out_path, "WEBP", quality=92, method=6)
            saved += 1
            print(f"  OK  {folder} -> {out_path.name} ({out_path.stat().st_size} B)")
        except Exception as e:
            failed.append((folder, str(e)))
            print(f"  ERR {folder}: {e}")

    print(f"\nDone: {saved}/{len(folders)} emojis saved in {OUT_DIR}")
    if failed:
        print("FAILED:", failed)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
