#!/usr/bin/env python3
"""Deploy ./public to Firebase Hosting using the Firebase Hosting REST API v1beta1
and $FIREBASE_SERVICE_ACCOUNT_JSON purely in memory (never writing credentials to disk).
Supports creating a friendly secondary site ID via --site / --ensure-site."""

import argparse
import base64
import gzip
import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

ROOT = Path(__file__).resolve().parent.parent
PUBLIC_DIR = ROOT / "public"
PROJECT_ID = "gen-lang-client-0486489431"
HOSTING_API = "https://firebasehosting.googleapis.com/v1beta1"


def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def get_access_token(sa: dict) -> str:
    now = int(time.time())
    header = b64u(json.dumps({"alg": "RS256", "typ": "JWT"}).encode("utf-8"))
    claim = b64u(
        json.dumps(
            {
                "iss": sa["client_email"],
                "scope": "https://www.googleapis.com/auth/firebase.hosting https://www.googleapis.com/auth/cloud-platform",
                "aud": sa["token_uri"],
                "exp": now + 3600,
                "iat": now,
            }
        ).encode("utf-8")
    )
    msg = f"{header}.{claim}".encode("ascii")
    key = serialization.load_pem_private_key(sa["private_key"].encode("utf-8"), password=None)
    sig = b64u(key.sign(msg, padding.PKCS1v15(), hashes.SHA256()))
    jwt = f"{header}.{claim}.{sig}"

    req = urllib.request.Request(
        sa["token_uri"],
        data=urllib.parse.urlencode(
            {"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": jwt}
        ).encode("utf-8"),
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))["access_token"]


def api_json(method: str, url: str, token: str, payload: dict | None = None) -> tuple[int, dict | str]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Authorization": f"Bearer {token}"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read().decode("utf-8")
            return r.status, (json.loads(body) if body else {})
    except urllib.error.HTTPError as e:
        err = e.read().decode("utf-8", errors="replace")[:800]
        return e.code, err


def ensure_site(candidates: list[str], token: str) -> str:
    # Check existing sites on this project first
    code, res = api_json("GET", f"{HOSTING_API}/projects/{PROJECT_ID}/sites?pageSize=100", token)
    if code == 200 and isinstance(res, dict):
        existing = {s["name"].rsplit("/", 1)[-1] for s in res.get("sites", [])}
        for c in candidates:
            if c in existing:
                print(f"[SITE] Reusing existing site '{c}' on project {PROJECT_ID}")
                return c

    for c in candidates:
        print(f"[SITE] Trying to create friendly site '{c}'...")
        code, res = api_json(
            "POST",
            f"{HOSTING_API}/projects/{PROJECT_ID}/sites?siteId={urllib.parse.quote(c, safe='')}",
            token,
            {},
        )
        if code in (200, 201):
            print(f"[SITE] Created '{c}' -> https://{c}.web.app")
            return c
        if code == 409:
            print(f"[SITE] '{c}' is already taken globally, trying next...")
            continue
        raise RuntimeError(f"SITE_CREATE_ERROR HTTP {code} for '{c}': {res}")
    raise RuntimeError(f"All candidate site IDs were unavailable: {candidates}")


def upload_blob(upload_url: str, digest: str, gz_bytes: bytes, token: str):
    url = f"{upload_url}/{digest}"
    req = urllib.request.Request(
        url,
        data=gz_bytes,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/octet-stream",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            r.read()
    except urllib.error.HTTPError as e:
        err = e.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"Upload failed ({digest[:10]}): HTTP {e.code} {err}") from e


def deploy_to_site(site_id: str, token: str):
    fb_cfg = json.loads((ROOT / "firebase.json").read_text(encoding="utf-8"))["hosting"]
    version_cfg = {
        "headers": [
            {"glob": h["source"], "headers": {kv["key"]: kv["value"] for kv in h["headers"]}}
            for h in fb_cfg.get("headers", [])
        ],
        "rewrites": [
            {"glob": rw["source"], "path": rw["destination"]}
            for rw in fb_cfg.get("rewrites", [])
        ],
    }
    print(f"[1/5] Creating Hosting version on '{site_id}'...")
    code, ver = api_json("POST", f"{HOSTING_API}/sites/{site_id}/versions", token, {"config": version_cfg})
    if code != 200 or not isinstance(ver, dict):
        raise RuntimeError(f"Create version failed HTTP {code}: {ver}")
    version_name = ver["name"]
    print(f"      Version: {version_name}")

    print("[2/5] Compressing and hashing public/ files...")
    path_to_hash: dict[str, str] = {}
    hash_to_gz: dict[str, bytes] = {}
    total_raw = 0
    total_gz = 0
    for f in sorted(PUBLIC_DIR.rglob("*")):
        if not f.is_file() or f.name.startswith("."):
            continue
        rel = "/" + f.relative_to(PUBLIC_DIR).as_posix()
        raw = f.read_bytes()
        gz = gzip.compress(raw, compresslevel=9, mtime=0)
        digest = hashlib.sha256(gz).hexdigest()
        path_to_hash[rel] = digest
        hash_to_gz[digest] = gz
        total_raw += len(raw)
        total_gz += len(gz)
    print(f"      Files: {len(path_to_hash)} | raw: {total_raw/1024/1024:.2f} MB | gzip: {total_gz/1024/1024:.2f} MB")

    print("[3/5] Populating file manifest...")
    code, pop = api_json("POST", f"{HOSTING_API}/{version_name}:populateFiles", token, {"files": path_to_hash})
    if code != 200 or not isinstance(pop, dict):
        raise RuntimeError(f"populateFiles failed HTTP {code}: {pop}")
    required = pop.get("uploadRequiredHashes", [])
    upload_url = pop.get("uploadUrl", "")
    print(f"      Uploads required: {len(required)} / {len(hash_to_gz)}")

    if required:
        print(f"[4/5] Uploading {len(required)} blobs...")
        done = 0
        with ThreadPoolExecutor(max_workers=10) as ex:
            futs = [ex.submit(upload_blob, upload_url, h, hash_to_gz[h], token) for h in required]
            for fut in as_completed(futs):
                fut.result()
                done += 1
        print(f"      Uploaded {done}/{len(required)} blobs OK")
    else:
        print("[4/5] All blobs already cached on Firebase Hosting!")

    print("[5/5] Finalizing version and releasing live...")
    code, res = api_json("PATCH", f"{HOSTING_API}/{version_name}?updateMask=status", token, {"status": "FINALIZED"})
    if code != 200:
        raise RuntimeError(f"Finalize failed HTTP {code}: {res}")
    code, rel = api_json(
        "POST",
        f"{HOSTING_API}/sites/{site_id}/releases?versionName={urllib.parse.quote(version_name, safe='')}",
        token,
        {"message": "Deploy Fala Thales! PWA"},
    )
    if code != 200 or not isinstance(rel, dict):
        raise RuntimeError(f"Release failed HTTP {code}: {rel}")
    print(f"      Release: {rel.get('name')} | type: {rel.get('type')}")
    print(f"\nLIVE URL: https://{site_id}.web.app")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", type=str, default=None, help="Target Firebase Hosting site ID")
    ap.add_argument("--ensure-site", action="store_true", help="Create the site if missing, trying fallbacks")
    args = ap.parse_args()

    sa_raw = os.environ.get("FIREBASE_SERVICE_ACCOUNT_JSON", "")
    if not sa_raw:
        raise SystemExit("FIREBASE_SERVICE_ACCOUNT_JSON is not set")
    sa = json.loads(sa_raw)
    print(f"[AUTH] Obtaining OAuth token for project '{PROJECT_ID}'...")
    token = get_access_token(sa)

    if args.ensure_site:
        candidates = [args.site] if args.site else ["fala-thales", "fala-thales-app", "falathales"]
        site_id = ensure_site(candidates, token)
    else:
        fb_cfg = json.loads((ROOT / "firebase.json").read_text(encoding="utf-8"))["hosting"]
        site_id = args.site or fb_cfg.get("site") or "fala-thales"

    deploy_to_site(site_id, token)


if __name__ == "__main__":
    main()
