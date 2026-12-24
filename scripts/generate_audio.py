#!/usr/bin/env python3
"""Batch-generate Fala Thales! audio via Gemini 3.8 Flash TTS, slice cleanly by silence,
layer gentle sensory-safe SFX, normalize loudness, encode lightweight mono MP3s, and write public/catalog.json."""

import argparse
import base64
import hashlib
import json
import math
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATALOG_SRC = ROOT / "scripts" / "catalog_source.json"
RAW_DIR = ROOT / "raw_audio"
SFX_DIR = RAW_DIR / "sfx"
AUDIO_OUT = ROOT / "public" / "audio"
EMOJIS_DIR = ROOT / "public" / "emojis"
CATALOG_OUT = ROOT / "public" / "catalog.json"

RAW_DIR.mkdir(parents=True, exist_ok=True)
SFX_DIR.mkdir(parents=True, exist_ok=True)
AUDIO_OUT.mkdir(parents=True, exist_ok=True)

TTS_MODEL = os.environ.get("TTS_MODEL", "gemini-3.8-flash-tts")
API_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
SR = 24000
TARGET_LUFS = -16.0
TOLERANCE_LU = 1.0


def key_from_folder(folder: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", folder.lower()).strip("-")


# ---------------------------------------------------------------------------
# Gentle sensory-safe SFX synthesizer (24kHz 16-bit mono WAV)
# ---------------------------------------------------------------------------
def write_wav(path: Path, samples: list[float], sr: int = SR):
    clamped = [max(-0.95, min(0.95, s)) for s in samples]
    data = struct.pack("<" + "h" * len(clamped), *(int(s * 32767) for s in clamped))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(data)


def env_ad(i: int, n: int, atk_s: float = 0.008, sr: int = SR) -> float:
    atk = max(1, int(atk_s * sr))
    if i < atk:
        return i / atk
    t = (i - atk) / max(1, n - atk)
    return math.exp(-4.5 * t)


def make_sfx_wav(kind: str) -> Path:
    out = SFX_DIR / f"{kind}.wav"
    if out.exists():
        return out

    buf: list[float] = []

    if kind == "sleigh":
        # Gentle shimmering sleigh bell jingles (0.42s)
        dur = 0.42
        n = int(SR * dur)
        buf = [0.0] * n
        hits = [(0.0, 0.28), (0.11, 0.24), (0.21, 0.30)]
        rng = random.Random(42)
        partials = [2637, 3136, 3951, 4698, 5274]
        for start_s, amp in hits:
            s0 = int(start_s * SR)
            hlen = int(0.18 * SR)
            phases = [rng.random() * 2 * math.pi for _ in partials]
            for j in range(hlen):
                idx = s0 + j
                if idx >= n:
                    break
                t = j / SR
                e = math.exp(-22.0 * t) * min(1.0, j / 40.0)
                val = sum(math.sin(2 * math.pi * f * t + ph) for f, ph in zip(partials, phases)) / len(partials)
                buf[idx] += amp * e * val

    elif kind == "bell":
        # Warm crystal bell dlim-dlom (0.50s)
        dur = 0.52
        n = int(SR * dur)
        buf = [0.0] * n
        notes = [(0.0, 1046.5), (0.22, 783.99)]
        for start_s, freq in notes:
            s0 = int(start_s * SR)
            hlen = int(0.32 * SR)
            for j in range(hlen):
                idx = s0 + j
                if idx >= n:
                    break
                t = j / SR
                e = math.exp(-9.0 * t) * min(1.0, j / 60.0)
                val = (0.65 * math.sin(2 * math.pi * freq * t)
                       + 0.25 * math.sin(2 * math.pi * freq * 2.0 * t)
                       + 0.10 * math.sin(2 * math.pi * freq * 3.01 * t))
                buf[idx] += 0.38 * e * val

    elif kind == "sparkle":
        # Magical pentatonic sparkle chime (0.40s)
        dur = 0.42
        n = int(SR * dur)
        buf = [0.0] * n
        notes = [(0.00, 1046.5), (0.06, 1318.5), (0.12, 1568.0), (0.18, 2093.0)]
        for start_s, freq in notes:
            s0 = int(start_s * SR)
            hlen = int(0.22 * SR)
            for j in range(hlen):
                idx = s0 + j
                if idx >= n:
                    break
                t = j / SR
                e = math.exp(-12.0 * t) * min(1.0, j / 50.0)
                val = 0.75 * math.sin(2 * math.pi * freq * t) + 0.25 * math.sin(2 * math.pi * freq * 2 * t)
                buf[idx] += 0.30 * e * val

    elif kind == "marimba":
        # Cheerful 4-note wooden marimba melody (0.48s)
        dur = 0.48
        n = int(SR * dur)
        buf = [0.0] * n
        notes = [(0.00, 523.25), (0.10, 659.25), (0.20, 783.99), (0.30, 1046.5)]
        for start_s, freq in notes:
            s0 = int(start_s * SR)
            hlen = int(0.18 * SR)
            for j in range(hlen):
                idx = s0 + j
                if idx >= n:
                    break
                t = j / SR
                e = math.exp(-18.0 * t) * min(1.0, j / 50.0)
                val = 0.8 * math.sin(2 * math.pi * freq * t) + 0.2 * math.sin(2 * math.pi * freq * 3.98 * t) * math.exp(-30 * t)
                buf[idx] += 0.38 * e * val

    elif kind == "horn":
        # Soft playful two-beep car horn (0.36s)
        dur = 0.36
        n = int(SR * dur)
        buf = [0.0] * n
        for start_s in (0.0, 0.17):
            s0 = int(start_s * SR)
            hlen = int(0.11 * SR)
            for j in range(hlen):
                idx = s0 + j
                if idx >= n:
                    break
                t = j / SR
                fade = min(1.0, j / 160.0) * min(1.0, (hlen - j) / 220.0)
                val = (0.55 * math.sin(2 * math.pi * 440 * t)
                       + 0.35 * math.sin(2 * math.pi * 554.37 * t)
                       + 0.10 * math.sin(2 * math.pi * 880 * t))
                buf[idx] += 0.32 * fade * val

    elif kind == "siren":
        # Gentle rounded two-tone fire-truck chime (0.46s)
        dur = 0.46
        n = int(SR * dur)
        buf = [0.0] * n
        phase = 0.0
        for i in range(n):
            t = i / SR
            freq = 620.0 if int(t / 0.23) % 2 == 0 else 490.0
            phase += 2 * math.pi * freq / SR
            fade = min(1.0, i / 240.0) * min(1.0, (n - i) / 360.0)
            buf[i] = 0.28 * fade * (0.8 * math.sin(phase) + 0.2 * math.sin(2 * phase))

    elif kind == "train":
        # Warm wooden-flute train whistle (0.46s)
        dur = 0.46
        n = int(SR * dur)
        buf = [0.0] * n
        for start_s, hdur in [(0.0, 0.18), (0.22, 0.22)]:
            s0 = int(start_s * SR)
            hlen = int(hdur * SR)
            for j in range(hlen):
                idx = s0 + j
                if idx >= n:
                    break
                t = j / SR
                fade = min(1.0, j / 240.0) * min(1.0, (hlen - j) / 480.0)
                val = (0.5 * math.sin(2 * math.pi * 392.0 * t)
                       + 0.4 * math.sin(2 * math.pi * 493.88 * t)
                       + 0.2 * math.sin(2 * math.pi * 587.33 * t))
                buf[idx] += 0.28 * fade * val

    elif kind == "rocket":
        # Soft rising synth whoosh (0.45s)
        dur = 0.45
        n = int(SR * dur)
        buf = [0.0] * n
        phase = 0.0
        rng = random.Random(7)
        lp = 0.0
        for i in range(n):
            u = i / max(1, n - 1)
            freq = 220.0 + 780.0 * (u ** 1.6)
            phase += 2 * math.pi * freq / SR
            noise = rng.uniform(-1.0, 1.0)
            lp = 0.85 * lp + 0.15 * noise
            env = math.sin(math.pi * u) ** 0.7
            buf[i] = env * (0.24 * math.sin(phase) + 0.14 * lp)

    elif kind == "bubbles":
        # 3 crisp soft cartoon water-bubble pops (0.40s)
        dur = 0.40
        n = int(SR * dur)
        buf = [0.0] * n
        pops = [(0.00, 380, 920), (0.13, 460, 1120), (0.26, 540, 1340)]
        for start_s, f0, f1 in pops:
            s0 = int(start_s * SR)
            hlen = int(0.085 * SR)
            phase = 0.0
            for j in range(hlen):
                idx = s0 + j
                if idx >= n:
                    break
                u = j / max(1, hlen - 1)
                freq = f0 + (f1 - f0) * (u ** 1.2)
                phase += 2 * math.pi * freq / SR
                env = math.sin(math.pi * u)
                buf[idx] += 0.36 * env * math.sin(phase)

    elif kind == "drum":
        # Warm friendly tum-tum-tá drum beat (0.46s)
        dur = 0.46
        n = int(SR * dur)
        buf = [0.0] * n
        rng = random.Random(99)
        for start_s, f0, f1, is_snare in [(0.0, 175, 82, False), (0.14, 195, 88, False), (0.28, 280, 120, True)]:
            s0 = int(start_s * SR)
            hlen = int(0.14 * SR)
            phase = 0.0
            for j in range(hlen):
                idx = s0 + j
                if idx >= n:
                    break
                t = j / SR
                freq = f1 + (f0 - f1) * math.exp(-32 * t)
                phase += 2 * math.pi * freq / SR
                e = math.exp(-20 * t) * min(1.0, j / 30.0)
                val = 0.55 * math.sin(phase)
                if is_snare:
                    val += 0.32 * rng.uniform(-1, 1) * math.exp(-35 * t)
                buf[idx] += 0.48 * e * val

    elif kind == "claps":
        # Soft friendly applause burst (0.36s)
        dur = 0.38
        n = int(SR * dur)
        buf = [0.0] * n
        rng = random.Random(123)
        for start_s in (0.0, 0.11, 0.22):
            s0 = int(start_s * SR)
            hlen = int(0.08 * SR)
            prev = 0.0
            for j in range(hlen):
                idx = s0 + j
                if idx >= n:
                    break
                t = j / SR
                raw = rng.uniform(-1.0, 1.0)
                # simple bandpass feel
                bp = raw - 0.65 * prev
                prev = raw
                e = math.exp(-42 * t) * min(1.0, j / 25.0)
                buf[idx] += 0.34 * e * bp
    else:
        raise ValueError(f"Unknown SFX kind: {kind}")

    write_wav(out, buf, SR)
    return out


# ---------------------------------------------------------------------------
# Gemini 3.8 Flash TTS Batch Calls
# ---------------------------------------------------------------------------
def call_tts_api(payload: dict, api_key: str) -> bytes:
    req = urllib.request.Request(
        API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "x-goog-api-key": api_key,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            body = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_text = e.read().decode("utf-8", errors="replace")[:1000]
        raise RuntimeError(f"TTS HTTP {e.code}: {err_text}") from e

    # Find last audio block in steps[].content[]
    audio_b64 = None
    for step in body.get("steps", []):
        if step.get("type") == "model_output":
            for c in step.get("content", []):
                if c.get("type") == "audio" and c.get("data"):
                    audio_b64 = c["data"]
    if not audio_b64:
        # Check alternate response shapes
        out_audio = body.get("output_audio") or {}
        audio_b64 = out_audio.get("data")
    if not audio_b64:
        raise RuntimeError(f"No audio block found in TTS response keys={list(body.keys())} preview={str(body)[:500]}")

    wav_bytes = base64.b64decode(audio_b64)
    if not wav_bytes.startswith(b"RIFF"):
        # Wrap headerless L16 PCM 24kHz mono into WAV
        tmp = bytearray()
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
            tmp_path = Path(tf.name)
        with wave.open(str(tmp_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(SR)
            wf.writeframes(wav_bytes)
        wav_bytes = tmp_path.read_bytes()
        tmp_path.unlink(missing_ok=True)
    return wav_bytes


def build_payload(items: list[dict], speakers: list[dict] | None, single_voice: str | None) -> dict:
    content = []
    for idx, item in enumerate(items):
        text = item["phrase"]
        if idx < len(items) - 1:
            text = f"{text} <long pause> <long pause> <long pause>"
        ann = {"type": "speech_metadata", "style": item.get("style", "warm, cheerful, clear Brazilian Portuguese for a young child")}
        if speakers:
            spk = speakers[idx % len(speakers)]["speaker"]
            ann["speaker"] = spk
        content.append({
            "type": "text",
            "text": text,
            "annotations": [ann],
        })

    if speakers:
        speech_cfg = {"speakers": speakers}
    else:
        speech_cfg = [{"voice": single_voice}]

    return {
        "model": TTS_MODEL,
        "input": [{"type": "user_input", "content": content}],
        "response_format": {"type": "audio"},
        "generation_config": {"speech_config": speech_cfg},
    }


# ---------------------------------------------------------------------------
# Silence Analysis & Partitioning
# ---------------------------------------------------------------------------
def read_wav_pcm(path: Path) -> tuple[list[int], int]:
    with wave.open(str(path), "rb") as wf:
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        sr = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    if sw != 2:
        raise RuntimeError(f"Expected 16-bit PCM WAV, got {sw*8}-bit")
    samples = list(struct.unpack("<" + "h" * (len(raw) // 2), raw))
    if ch > 1:
        samples = samples[::ch]
    return samples, sr


def write_pcm_slice(path: Path, samples: list[int], sr: int):
    # Trim leading/trailing very quiet tail inside slice + gentle fade in/out
    if not samples:
        raise ValueError("Empty slice")
    peak = max(abs(x) for x in samples) or 1
    thr = max(120, int(peak * 0.015))
    win = int(0.010 * sr)

    def win_rms(start: int) -> float:
        seg = samples[start:start + win]
        if not seg:
            return 0.0
        return math.sqrt(sum(s * s for s in seg) / len(seg))

    first = 0
    while first < len(samples) - win and win_rms(first) < thr:
        first += win
    last = len(samples)
    while last > first + win and win_rms(last - win) < thr:
        last -= win

    pad_l = int(0.025 * sr)
    pad_r = int(0.040 * sr)
    s0 = max(0, first - pad_l)
    s1 = min(len(samples), last + pad_r)
    sl = samples[s0:s1]

    # 15ms fade-in, 30ms fade-out to avoid clicks
    fi = min(int(0.015 * sr), len(sl) // 4)
    fo = min(int(0.030 * sr), len(sl) // 4)
    out = []
    for i, x in enumerate(sl):
        g = 1.0
        if i < fi:
            g = i / max(1, fi)
        elif i >= len(sl) - fo:
            g = (len(sl) - i) / max(1, fo)
        out.append(int(x * g))

    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(struct.pack("<" + "h" * len(out), *out))


def find_split_segments(samples: list[int], sr: int, expected_n: int) -> tuple[list[tuple[int, int]] | None, dict]:
    """Partition WAV into expected_n speech segments using the longest silence gaps."""
    win_ms = 20
    win = int(sr * win_ms / 1000)
    n_wins = len(samples) // win
    rms = []
    for i in range(n_wins):
        seg = samples[i * win:(i + 1) * win]
        rms.append(math.sqrt(sum(s * s for s in seg) / len(seg)))

    peak_rms = max(rms) if rms else 1.0
    # Adaptive silence threshold: -36 dB relative to peak RMS, floor 180
    thr = max(180.0, peak_rms * (10 ** (-36 / 20)))

    # Locate active speech bounds (skip outer leading/trailing silence)
    active = [i for i, v in enumerate(rms) if v >= thr]
    if not active:
        return None, {"error": "No speech detected"}
    a_start, a_end = active[0], active[-1]

    if expected_n == 1:
        return [(a_start * win, (a_end + 1) * win)], {"min_gap_s": None, "segs": 1}

    # Find all silent runs strictly inside [a_start, a_end]
    gaps = []
    i = a_start
    while i <= a_end:
        if rms[i] < thr:
            j = i
            while j <= a_end and rms[j] < thr:
                j += 1
            dur_s = (j - i) * win_ms / 1000.0
            gaps.append((dur_s, i, j))
            i = j
        else:
            i += 1

    # Need expected_n - 1 gaps; choose the longest ones that still leave >= 0.25s speech per segment
    gaps_desc = sorted(gaps, key=lambda g: g[0], reverse=True)
    # Try greedy selection of longest gaps with minimum speech duration constraint
    chosen = []
    for g in gaps_desc:
        if len(chosen) == expected_n - 1:
            break
        # Check speech duration on both sides relative to already chosen + bounds
        cand = sorted(chosen + [g], key=lambda x: x[1])
        ok = True
        prev_end = a_start
        for _, gs, ge in cand:
            if (gs - prev_end) * win_ms / 1000.0 < 0.28:
                ok = False
                break
            prev_end = ge
        if (a_end - prev_end) * win_ms / 1000.0 < 0.28:
            ok = False
        if ok:
            chosen.append(g)

    if len(chosen) != expected_n - 1:
        top_durs = [round(x[0], 2) for x in gaps_desc[:expected_n + 4]]
        return None, {"error": f"Only found {len(chosen)} valid gaps for {expected_n} items", "top_gaps_s": top_durs, "total_dur_s": round(len(samples)/sr, 2)}

    chosen.sort(key=lambda x: x[1])
    segs = []
    prev = a_start
    for _, gs, ge in chosen:
        segs.append((prev * win, gs * win))
        prev = ge
    segs.append((prev * win, (a_end + 1) * win))

    seg_durs = [round((e - s) / sr, 2) for s, e in segs]
    gap_durs = [round(g[0], 2) for g in chosen]
    # Also find the longest UNCHOSEN gap to measure separation margin
    chosen_set = {(g[1], g[2]) for g in chosen}
    unchosen = [g[0] for g in gaps if (g[1], g[2]) not in chosen_set]
    max_unchosen = round(max(unchosen), 2) if unchosen else 0.0

    info = {
        "total_dur_s": round(len(samples) / sr, 2),
        "min_gap_s": min(gap_durs),
        "max_gap_s": max(gap_durs),
        "max_unchosen_gap_s": max_unchosen,
        "min_seg_s": min(seg_durs),
        "max_seg_s": max(seg_durs),
        "gap_durs": gap_durs,
        "seg_durs": seg_durs,
    }
    return segs, info


def measure_lufs(path: Path) -> float:
    log = subprocess.run(
        ["ffmpeg", "-nostats", "-i", str(path), "-af", "ebur128", "-f", "null", "-"],
        capture_output=True, text=True, check=True,
    ).stderr
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", log)[-1])


def encode_leveled(src: Path, mp3_out: Path):
    """Codifica src em MP3 perto de TARGET_LUFS com ganho + limitador.

    O loudnorm em uma passada erra em clipes de 1-2 s. Cada tentativa parte de
    src, então há uma única codificação com perdas sobre a origem."""
    gain = 0.0
    for _ in range(6):
        subprocess.run([
            "ffmpeg", "-y", "-v", "error", "-i", str(src),
            "-af", f"volume={gain:.2f}dB,alimiter=limit=0.79:level=false",
            "-c:a", "libmp3lame", "-b:a", "64k", "-ac", "1", "-ar", str(SR),
            str(mp3_out),
        ], check=True)
        error = TARGET_LUFS - measure_lufs(mp3_out)
        if error <= TOLERANCE_LU:
            return
        gain += error
    print(f"[VOLUME] {mp3_out.name}: ainda {error:.1f} LU abaixo do alvo")


def relevel_existing():
    """Nivela os MP3s já publicados (não precisa de API key nem de raw_audio/)."""
    changed = 0
    for mp3 in sorted(AUDIO_OUT.glob("*.mp3")):
        if measure_lufs(mp3) >= TARGET_LUFS - TOLERANCE_LU:
            continue
        with tempfile.TemporaryDirectory() as td:
            original = Path(td) / mp3.name
            shutil.copy(mp3, original)
            encode_leveled(original, mp3)
        changed += 1
    print(f"[VOLUME] {changed} MP3s ajustados")


def encode_mp3(voice_wav: Path, mp3_out: Path, sfx_kind: str | None = None):
    with tempfile.TemporaryDirectory() as td:
        mixed = Path(td) / "mixed.wav"
        if sfx_kind:
            sfx_wav = make_sfx_wav(sfx_kind)
            # Gentle intro SFX followed slightly overlapped with voice (voice starts at 240ms)
            inputs = [
                "-i", str(sfx_wav),
                "-i", str(voice_wav),
                "-filter_complex",
                "[0:a]volume=0.85[s];[1:a]adelay=240|240[v];[s][v]amix=inputs=2:duration=longest:normalize=0,loudnorm=I=-16:TP=-2:LRA=9[out]",
                "-map", "[out]",
            ]
        else:
            inputs = ["-i", str(voice_wav), "-af", "loudnorm=I=-16:TP=-2:LRA=9"]
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", *inputs, "-ac", "1", "-ar", str(SR), str(mixed)],
            check=True,
        )
        encode_leveled(mixed, mp3_out)


def process_batch(name: str, items: list[dict], speakers: list[dict] | None, single_voice: str | None, api_key: str, allow_bisect: bool = True) -> dict:
    wav_path = RAW_DIR / f"{name}.wav"
    if not wav_path.exists() or wav_path.stat().st_size < 1000:
        print(f"[TTS] Generating batch '{name}' ({len(items)} items) with {TTS_MODEL}...")
        payload = build_payload(items, speakers, single_voice)
        wav_bytes = call_tts_api(payload, api_key)
        wav_path.write_bytes(wav_bytes)
        print(f"      Saved {wav_path.name} ({len(wav_bytes) // 1024} KB)")
    else:
        print(f"[CACHE] Reusing {wav_path.name} ({wav_path.stat().st_size // 1024} KB)")

    samples, sr = read_wav_pcm(wav_path)
    segs, info = find_split_segments(samples, sr, len(items))
    print(f"[SPLIT] '{name}': {info}")

    # Strict quality check: min split gap >= 0.50s, margin check, reasonable segment durations
    clean = (
        segs is not None
        and len(segs) == len(items)
        and (info.get("min_gap_s") is None or info["min_gap_s"] >= 0.50)
        and info.get("min_seg_s", 1.0) >= 0.25
        and info.get("max_seg_s", 1.0) <= 9.5
        and (info.get("min_gap_s") is None or info["min_gap_s"] >= info.get("max_unchosen_gap_s", 0.0) * 1.12 or info["min_gap_s"] >= 0.90)
    )

    if not clean:
        if allow_bisect and len(items) >= 2:
            mid = len(items) // 2
            print(f"[BISECT] '{name}' split quality insufficient — splitting into '{name}_a' ({mid}) and '{name}_b' ({len(items)-mid})")
            r1 = process_batch(f"{name}_a", items[:mid], speakers, single_voice, api_key, allow_bisect=False)
            r2 = process_batch(f"{name}_b", items[mid:], speakers, single_voice, api_key, allow_bisect=False)
            return {**r1, **r2}
        else:
            raise RuntimeError(f"Failed clean silence split for batch '{name}' even without bisect: {info}")

    results = {}
    with tempfile.TemporaryDirectory() as td:
        for item, (s0, s1) in zip(items, segs):
            slice_wav = Path(td) / f"{item['id']}.wav"
            write_pcm_slice(slice_wav, samples[s0:s1], sr)
            mp3_out = AUDIO_OUT / f"{item['id']}.mp3"
            encode_mp3(slice_wav, mp3_out, item.get("sfx"))
            results[item["id"]] = mp3_out.stat().st_size
    print(f"[MP3] '{name}': exported {len(results)} MP3s OK")
    return results


def get_duration(path: Path) -> float:
    out = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(path)
    ], text=True).strip()
    return float(out)


def versioned(url: str) -> str:
    """Acrescenta o hash do conteúdo, para um arquivo regravado ganhar URL nova."""
    digest = hashlib.sha256((ROOT / "public" / url.lstrip("/")).read_bytes()).hexdigest()[:8]
    return f"{url}?v={digest}"


def build_public_catalog(catalog_src: dict):
    categories = []
    for cat in catalog_src["categories"]:
        c = {
            "id": cat["id"],
            "label": cat["label"],
            "iconType": cat["iconType"],
            "accent": cat["accent"],
        }
        if cat["iconType"] == "emoji":
            ekey = key_from_folder(cat["iconFolder"])
            c["iconUrl"] = versioned(f"/emojis/{ekey}.webp")
        else:
            c["iconText"] = cat["iconText"]
        categories.append(c)

    items = []
    for it in catalog_src["items"]:
        ekey = key_from_folder(it["emojiFolder"])
        emoji_path = EMOJIS_DIR / f"{ekey}.webp"
        audio_path = AUDIO_OUT / f"{it['id']}.mp3"
        assert emoji_path.exists(), f"Missing emoji file: {emoji_path}"
        assert audio_path.exists(), f"Missing audio file: {audio_path}"
        entry = {
            "id": it["id"],
            "category": it["category"],
            "label": it["label"],
            "phrase": it["phrase"].replace("<laugh>", "").replace("<chuckle>", "").replace("...", " ").strip(),
            "emojiUrl": versioned(f"/emojis/{ekey}.webp"),
            "audioUrl": versioned(f"/audio/{it['id']}.mp3"),
        }
        # Clean extra double spaces in displayed caption
        entry["phrase"] = re.sub(r"\s+", " ", entry["phrase"]).strip()
        if it.get("letter"):
            entry["letter"] = it["letter"]
        if it.get("tileColor"):
            entry["tileColor"] = it["tileColor"]
        if it.get("featured"):
            entry["featured"] = True
        items.append(entry)

    CATALOG_OUT.write_text(
        json.dumps({"categories": categories, "items": items}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"[CATALOG] Wrote {CATALOG_OUT} ({len(categories)} categories, {len(items)} items)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke-natal", action="store_true", help="Only run natal batch first")
    ap.add_argument("--only", type=str, help="Run only comma-separated batch names")
    ap.add_argument("--relevel", action="store_true", help="Level existing MP3s and rewrite catalog.json (no API key)")
    args = ap.parse_args()

    if args.relevel:
        relevel_existing()
        build_public_catalog(json.loads(CATALOG_SRC.read_text(encoding="utf-8")))
        return

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise SystemExit("GEMINI_API_KEY not set")

    catalog_src = json.loads(CATALOG_SRC.read_text(encoding="utf-8"))
    by_cat: dict[str, list[dict]] = {}
    for it in catalog_src["items"]:
        by_cat.setdefault(it["category"], []).append(it)

    batches = [
        ("natal", by_cat["natal"], None, "pt-br-concierge-3"),
        ("falar", by_cat["falar"], [{"speaker": "A", "voice": "pt-br-concierge-4"}, {"speaker": "B", "voice": "pt-br-techagent-4"}], None),
        ("quero", by_cat["quero"], [{"speaker": "A", "voice": "pt-br-assistant-6"}, {"speaker": "B", "voice": "pt-br-commercial-5"}], None),
        ("sentir", by_cat["sentir"], [{"speaker": "A", "voice": "pt-br-podcaster-12"}, {"speaker": "B", "voice": "pt-br-storyteller-2"}], None),
        ("abc_1", by_cat["abc"][:13], [{"speaker": "A", "voice": "pt-br-training-7"}, {"speaker": "B", "voice": "pt-br-tutor-7"}], None),
        ("abc_2", by_cat["abc"][13:], [{"speaker": "A", "voice": "pt-br-concierge-4"}, {"speaker": "B", "voice": "pt-br-techagent-4"}], None),
        ("123", by_cat["123"], [{"speaker": "A", "voice": "pt-br-podcaster-12"}, {"speaker": "B", "voice": "pt-br-commercial-5"}], None),
        ("sons_1", by_cat["sons"][:9], [{"speaker": "A", "voice": "pt-br-storyteller-4"}, {"speaker": "B", "voice": "pt-br-training-7"}], None),
        ("sons_2", by_cat["sons"][9:], [{"speaker": "A", "voice": "pt-br-storyteller-4"}, {"speaker": "B", "voice": "pt-br-training-7"}], None),
    ]

    if args.smoke_natal:
        batches = [b for b in batches if b[0] == "natal"]
    elif args.only:
        want = set(x.strip() for x in args.only.split(","))
        batches = [b for b in batches if b[0] in want]

    for name, items, speakers, single_voice in batches:
        process_batch(name, items, speakers, single_voice, api_key)

    if not args.smoke_natal and not args.only:
        # Full verification gate
        total_bytes = 0
        bad = []
        for it in catalog_src["items"]:
            p = AUDIO_OUT / f"{it['id']}.mp3"
            if not p.exists():
                bad.append((it["id"], "MISSING"))
                continue
            sz = p.stat().st_size
            total_bytes += sz
            dur = get_duration(p)
            if sz < 2000 or sz > 250000 or dur < 0.30 or dur > 9.5:
                bad.append((it["id"], f"size={sz} dur={dur:.2f}s"))
        print(f"\n[VERIFY] {len(catalog_src['items'])} items, total MP3 size: {total_bytes/1024/1024:.2f} MB")
        if bad:
            print("[VERIFY WARN/FAIL]:", bad)
            raise SystemExit(1)
        build_public_catalog(catalog_src)


if __name__ == "__main__":
    main()
