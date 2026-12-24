#!/usr/bin/env python3
"""Slice all 9 cached raw WAV batches + 1 tiny patch batch (letra-t & beijo) into
104 verified, loudness-normalized mono MP3s with gentle SFX, verify every clip,
and emit public/catalog.json."""

import base64
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import generate_audio as ga

KEY = os.environ["GEMINI_API_KEY"]
VERIFY_URL = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={KEY}"


def mmss_to_sec(s: str) -> float:
    s = str(s).strip()
    if ":" in s:
        m, sec = s.split(":", 1)
        return int(m) * 60 + float(sec)
    return float(s)


def all_silence_gaps(samples: list[int], sr: int, min_gap_s: float = 0.16) -> list[tuple[float, float, float]]:
    """Return list of (start_s, end_s, dur_s) for all silent runs >= min_gap_s."""
    win_ms = 20
    win = int(sr * win_ms / 1000)
    n_wins = len(samples) // win
    rms = [math.sqrt(sum(x * x for x in samples[i * win:(i + 1) * win]) / win) for i in range(n_wins)]
    peak = max(rms) if rms else 1.0
    thr = max(160.0, peak * (10 ** (-36 / 20)))
    gaps = []
    i = 0
    while i < n_wins:
        if rms[i] < thr:
            j = i
            while j < n_wins and rms[j] < thr:
                j += 1
            dur = (j - i) * win_ms / 1000.0
            if dur >= min_gap_s:
                gaps.append((i * win_ms / 1000.0, j * win_ms / 1000.0, dur))
            i = j
        else:
            i += 1
    return gaps


def snap_range(samples: list[int], sr: int, gaps: list[tuple[float, float, float]], approx_start: float, approx_end: float) -> tuple[int, int]:
    total_s = len(samples) / sr
    # Snap start to nearest silence END within ±0.8s (or 0.0 if near start)
    if approx_start <= 0.35:
        s_sec = 0.0
    else:
        cands = [g for g in gaps if abs(g[1] - approx_start) <= 0.9 or (g[0] - 0.3 <= approx_start <= g[1] + 0.3)]
        if cands:
            best = max(cands, key=lambda g: g[2] - 0.5 * abs(g[1] - approx_start))
            s_sec = best[1]
        else:
            s_sec = approx_start

    # Snap end to nearest silence START within ±0.8s (or total_s if near end)
    if total_s - approx_end <= 0.35:
        e_sec = total_s
    else:
        cands = [g for g in gaps if abs(g[0] - approx_end) <= 0.9 or (g[0] - 0.3 <= approx_end <= g[1] + 0.3)]
        if cands:
            best = max(cands, key=lambda g: g[2] - 0.5 * abs(g[0] - approx_end))
            e_sec = best[0]
        else:
            e_sec = approx_end

    s_idx = max(0, min(len(samples) - 1, int(s_sec * sr)))
    e_idx = max(s_idx + int(0.25 * sr), min(len(samples), int(e_sec * sr)))
    return s_idx, e_idx


def export_item(item: dict, samples: list[int], sr: int, s_idx: int, e_idx: int):
    with tempfile.TemporaryDirectory() as td:
        slice_wav = Path(td) / f"{item['id']}.wav"
        ga.write_pcm_slice(slice_wav, samples[s_idx:e_idx], sr)
        mp3_out = ga.AUDIO_OUT / f"{item['id']}.mp3"
        ga.encode_mp3(slice_wav, mp3_out, item.get("sfx"))


def transcribe_mp3(path: Path) -> str:
    b64 = base64.b64encode(path.read_bytes()).decode()
    p = {"contents": [{"parts": [{"inline_data": {"mime_type": "audio/mp3", "data": b64}}, {"text": "Transcribe verbatim in Portuguese (1 line, no extra commentary)."}]}]}
    req = urllib.request.Request(VERIFY_URL, data=json.dumps(p).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())["candidates"][0]["content"]["parts"][0]["text"].strip()


def align_batch_with_gemini(wav_path: Path, items: list[dict]) -> list[tuple[float, float]]:
    """Ask gemini-2.5-flash to map each expected item strictly to [start, end] MM:SS.s timestamps."""
    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tf:
        mp3 = Path(tf.name)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(wav_path), "-ac", "1", "-ar", "16000", "-b:a", "24k", str(mp3)], check=True)
    b64 = base64.b64encode(mp3.read_bytes()).decode()
    mp3.unlink(missing_ok=True)
    expected_list = "\n".join(f"{i+1}. {it['id']}: {it['phrase']}" for i, it in enumerate(items))
    prompt = (
        f"This Brazilian Portuguese audio contains these {len(items)} items in order (note: the last item may occasionally be repeated, ignore any duplicate at the very end). "
        f"Return exact start and end timestamps (seconds with 2 decimals) for EACH item:\n{expected_list}\n"
        'Return ONLY JSON array of objects: [{"id":"...","start":0.0,"end":1.8}, ...].'
    )
    payload = {
        "contents": [{"parts": [{"inline_data": {"mime_type": "audio/mp3", "data": b64}}, {"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0},
    }
    req = urllib.request.Request(VERIFY_URL, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        res = json.loads(r.read().decode())
    arr = json.loads(res["candidates"][0]["content"]["parts"][0]["text"])
    if len(arr) != len(items):
        raise RuntimeError(f"Expected {len(items)} aligned items for {wav_path.name}, got {len(arr)}: {arr}")
    return [(float(x["start"]), float(x["end"])) for x in arr]


def main():
    catalog_src = json.loads(ga.CATALOG_SRC.read_text(encoding="utf-8"))
    by_cat = {}
    for it in catalog_src["items"]:
        by_cat.setdefault(it["category"], []).append(it)
    by_id = {it["id"]: it for it in catalog_src["items"]}

    # 1. Generate 1 tiny patch batch on gemini-3.8-flash-lite-tts for crystal-clear "Tê de Tales" & "Um beijo bem grande! Muá!"
    patch_wav = ga.RAW_DIR / "patch_t_beijo.wav"
    patch_items = [
        {**by_id["letra-t"], "phrase": "Tê! Tê de Tales! E de tartaruga!", "style": "super joyful, warm, energetic, crystal clear Brazilian Portuguese celebrating the boy Tales"},
        {**by_id["beijo"], "phrase": "Um beijo bem grande! Muá!", "style": "affectionate, warm, playful, with a cute kiss sound muá"},
    ]
    if not patch_wav.exists():
        ga.TTS_MODEL = "gemini-3.8-flash-lite-tts"
        print("[TTS] Generating patch_t_beijo.wav (2 items) on gemini-3.8-flash-lite-tts...")
        payload = ga.build_payload(patch_items, [{"speaker": "A", "voice": "pt-br-concierge-4"}, {"speaker": "B", "voice": "pt-br-assistant-6"}], None)
        patch_wav.write_bytes(ga.call_tts_api(payload, KEY))
        print(f"      Saved {patch_wav.name} ({patch_wav.stat().st_size // 1024} KB)")

    # 2. Clean silence-split batches already 100% verified (natal, falar, quero, abc_1, sons_2)
    clean_batches = [
        ("natal", by_cat["natal"]),
        ("falar", by_cat["falar"]),
        ("quero", by_cat["quero"]),
        ("abc_1", by_cat["abc"][:13]),
        ("sons_2", by_cat["sons"][9:]),
    ]
    for name, items in clean_batches:
        samples, sr = ga.read_wav_pcm(ga.RAW_DIR / f"{name}.wav")
        segs, info = ga.find_split_segments(samples, sr, len(items))
        assert segs and len(segs) == len(items), f"Unexpected split failure for {name}: {info}"
        for it, (s0, s1) in zip(items, segs):
            export_item(it, samples, sr, s0, s1)
        print(f"[EXPORT] {name}: {len(items)} items (silence-split verified)")

    # 3. Gemini-aligned + silence-snapped batches (sentir, abc_2, 123, sons_1, patch_t_beijo)
    aligned_batches = [
        ("sentir", by_cat["sentir"]),
        ("abc_2", by_cat["abc"][13:]),
        ("123", by_cat["123"]),
        ("sons_1", by_cat["sons"][:9]),
        ("patch_t_beijo", patch_items),
    ]
    for name, items in aligned_batches:
        wav_path = ga.RAW_DIR / f"{name}.wav"
        samples, sr = ga.read_wav_pcm(wav_path)
        gaps = all_silence_gaps(samples, sr, min_gap_s=0.14)
        approx_ranges = align_batch_with_gemini(wav_path, items)
        print(f"[ALIGN] {name} ({len(items)} items):")
        for it, (a0, a1) in zip(items, approx_ranges):
            s_idx, e_idx = snap_range(samples, sr, gaps, a0, a1)
            dur = (e_idx - s_idx) / sr
            print(f"   {it['id']:14s} approx={a0:5.2f}-{a1:5.2f}  snap={s_idx/sr:5.2f}-{e_idx/sr:5.2f} ({dur:.2f}s)")
            # Export patch items only for their final ids (override abc_2 letra-t and sentir beijo!)
            export_item(it, samples, sr, s_idx, e_idx)

    # 4. Verify all 104 MP3 files exist, reasonable size and duration
    total_bytes = 0
    bad = []
    for it in catalog_src["items"]:
        p = ga.AUDIO_OUT / f"{it['id']}.mp3"
        if not p.exists():
            bad.append((it["id"], "MISSING"))
            continue
        sz = p.stat().st_size
        dur = ga.get_duration(p)
        total_bytes += sz
        if sz < 2500 or sz > 250000 or dur < 0.35 or dur > 9.5:
            bad.append((it["id"], f"size={sz} dur={dur:.2f}s"))
    print(f"\n[VERIFY] Total items: {len(catalog_src['items'])}, total MP3 size: {total_bytes/1024/1024:.2f} MB")
    if bad:
        print("[VERIFY ISSUES]:", bad)
        raise SystemExit(1)

    # 5. Spot-check transcription of key individual MP3s!
    print("\n[SPOT-CHECK] Transcribing key exported MP3s:")
    for sid in ["papai-noel", "sim", "agua", "medo", "sono", "beijo", "letra-t", "letra-z", "num-5", "sapo", "foguete", "tambor"]:
        txt = transcribe_mp3(ga.AUDIO_OUT / f"{sid}.mp3")
        print(f"   {sid:14s} -> {txt}")

    # 6. Emit public/catalog.json
    ga.build_public_catalog(catalog_src)


if __name__ == "__main__":
    main()
