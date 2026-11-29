"""
AI Eurodisco Mixer & EQ  -  standalone version (no other tabs)

Requires only: numpy, scipy, gradio  (optional: psutil for CPU/RAM, pywin32 for Mouse Chord)

Generator:
  CFG 1-10          sidechain pumping, bass harmonics, bell lead
  Kick Punch 0-100  0 = warm LinnDrum style, 50 = original kick, 100 = club
  Variation 0-100   melody changes in the 2nd half of the loop + detune/chorus
  BPM 100-145       the loop is always a whole (even) number of 4/4 bars
  Prompt            "128 bpm", "Modern Talking", "Afro House", "soft/warm kick",
                    "hard/punchy kick", "major/minor", "F# minor", "C major"
                    (Slovene keywords such as "dur/mol" and "C dur" also work)
Run:    D:\\ultimate-rvc\\.venv\\Scripts\\python.exe eurodisco_mixer.py
Opens at http://127.0.0.1:7860
"""
import os
import re
import shutil
import struct
import subprocess
import threading
import time
import ctypes
import unicodedata

import numpy as np
from scipy.io import wavfile
from scipy.signal import butter, lfilter
import gradio as gr

# ---------------------------------------------------------------------------
# Folders (change if needed; can also be set via environment variables)
# ---------------------------------------------------------------------------
PROJECT_DIR = os.environ.get("EURO_OUT", "D:\\SELF_MUSIC AI")              # WAV stems go here
MATRIX_DIR = os.environ.get("EURO_MATRIX", "C:\\stable-audio-studio")      # Mouse Chord file list goes here
MATRIX_TXT_PATH = os.path.join(MATRIX_DIR, "zadnji_studio_zvok.txt")
MATRIX_WAV_PATH = os.path.join(MATRIX_DIR, "zadnji_studio_zvok.wav")

os.makedirs(PROJECT_DIR, exist_ok=True)
os.makedirs(MATRIX_DIR, exist_ok=True)

IS_WIN = os.name == "nt"
try:
    import win32clipboard
    import win32con
    PYWIN32 = True
except ImportError:
    PYWIN32 = False


# ---------------------------------------------------------------------------
# Mouse Chord: right + left click -> all 6 stems to the clipboard + Ctrl+V (Ableton)
# ---------------------------------------------------------------------------
def _ctrl_v():
    u = ctypes.windll.user32
    u.keybd_event(0x11, 0, 0, 0)
    u.keybd_event(0x56, 0, 0, 0)
    u.keybd_event(0x56, 0, 2, 0)
    u.keybd_event(0x11, 0, 2, 0)


def _files_to_clipboard(paths):
    """Puts a list of files on the clipboard as CF_HDROP (like Explorer's 'Copy')."""
    from ctypes import wintypes

    dropfiles = struct.pack("<IiiII", 20, 0, 0, 0, 1)  # pFiles, pt.x, pt.y, fNC, fWide
    body = b"".join(p.encode("utf-16-le") + b"\x00\x00" for p in paths) + b"\x00\x00"
    data = dropfiles + body

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GlobalAlloc.restype = wintypes.HGLOBAL
    k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    k32.GlobalUnlock.restype = wintypes.BOOL
    k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    k32.GlobalFree.restype = wintypes.HGLOBAL
    k32.GlobalFree.argtypes = [wintypes.HGLOBAL]

    h = k32.GlobalAlloc(0x0002 | 0x2000, len(data))  # MOVEABLE | DDESHARE
    if not h:
        raise MemoryError("GlobalAlloc failed")
    ptr = k32.GlobalLock(h)
    if not ptr:
        k32.GlobalFree(h)
        raise MemoryError("GlobalLock failed")
    ctypes.memmove(ptr, data, len(data))
    k32.GlobalUnlock(h)

    opened = handed_over = False
    try:
        win32clipboard.OpenClipboard()
        opened = True
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardData(win32con.CF_HDROP, h)
        handed_over = True
    finally:
        if opened:
            win32clipboard.CloseClipboard()
        if not handed_over:
            k32.GlobalFree(h)


def mouse_chord_loop():
    if not IS_WIN:
        return
    if not PYWIN32:
        print("⚠️ [MOUSE CHORD] pywin32 is not installed - Mouse Chord is disabled.")
        return
    print("📢 [MOUSE CHORD] Active: hold RIGHT click + press LEFT click.")
    user32 = ctypes.windll.user32
    left_was_down = False
    last_trigger = 0.0
    while True:
        try:
            time.sleep(0.01)
            right = user32.GetAsyncKeyState(0x02) & 0x8000
            left = user32.GetAsyncKeyState(0x01) & 0x8000
            if not right:
                left_was_down = False
                continue
            if left and not left_was_down:
                left_was_down = True
                now = time.time()
                if now - last_trigger < 0.4:
                    continue
                last_trigger = now
                if not os.path.exists(MATRIX_TXT_PATH):
                    print("⚠️ [MOUSE CHORD] Mix the audio first.")
                    continue
                with open(MATRIX_TXT_PATH, "r", encoding="utf-8") as f:
                    paths = [os.path.abspath(l.strip()) for l in f if l.strip()]
                paths = [p for p in paths if os.path.exists(p)]
                if not paths:
                    print("⚠️ [MOUSE CHORD] The files no longer exist.")
                    continue
                print(f"🖱️ [MOUSE CHORD] {len(paths)} files -> clipboard")
                user32.mouse_event(0x0004, 0, 0, 0, 0)  # release the left button
                time.sleep(0.02)
                try:
                    _files_to_clipboard(paths)
                    _ctrl_v()
                    print("⚡ [MOUSE CHORD] Drop into Ableton succeeded!")
                except Exception as e:
                    print(f"🚨 [MOUSE CHORD] Error: {e}")
            elif not left:
                left_was_down = False
        except Exception as e:
            print(f"🚨 [MOUSE CHORD] Loop error: {e}")
            time.sleep(0.5)


# ---------------------------------------------------------------------------
# Hardware monitor (no torch)
# ---------------------------------------------------------------------------
LATEST_STATS = {"cpu": "0%", "temp": "N/A", "gpu": "N/A", "gtemp": "N/A", "vram": "N/A", "ram": "0/0 GB"}


def monitor_loop():
    try:
        import psutil
    except ImportError:
        psutil = None
    gpu_ok = True
    while True:
        try:
            if psutil:
                LATEST_STATS["cpu"] = f"{psutil.cpu_percent(interval=0.2):.1f}%"
                r = psutil.virtual_memory()
                LATEST_STATS["ram"] = f"{r.used / 1024**3:.1f}/{r.total / 1024**3:.1f} GB"
            if gpu_ok:
                try:
                    out = subprocess.check_output(
                        ["nvidia-smi", "--query-gpu=temperature.gpu,utilization.gpu,memory.used,memory.total",
                         "--format=csv,noheader,nounits"],
                        text=True, timeout=3, creationflags=0x08000000 if IS_WIN else 0,
                    ).strip().splitlines()[0]
                    d = [x.strip() for x in out.split(",")]
                    LATEST_STATS.update(gtemp=f"{d[0]} °C", gpu=f"{d[1]}%", vram=f"{d[2]}/{d[3]} MB")
                except Exception:
                    gpu_ok = False
        except Exception:
            pass
        time.sleep(1.0)


def get_hardware_stats():
    return (LATEST_STATS["cpu"], LATEST_STATS["temp"], LATEST_STATS["gpu"], LATEST_STATS["gtemp"],
            LATEST_STATS["vram"], LATEST_STATS["ram"])


# ---------------------------------------------------------------------------
# DSP: master EQ + generator
# ---------------------------------------------------------------------------
def butter_filter(sig, cutoff, fs, btype, order=1):
    b, a = butter(order, cutoff / (0.5 * fs), btype=btype, analog=False)
    return lfilter(b, a, sig)


def apply_master_eq(sig, fs, db_low, db_high):
    if np.max(np.abs(sig)) == 0:
        return sig
    gain_low = 10.0 ** (float(db_low) / 20.0)
    gain_high = 10.0 ** (float(db_high) / 20.0)
    low = butter_filter(sig, 300.0, fs, "low")
    high = butter_filter(sig, 4000.0, fs, "high")
    b, a = butter(1, [300.0 / (0.5 * fs), 4000.0 / (0.5 * fs)], btype="bandpass", analog=False)
    mid = lfilter(b, a, sig)
    return low * gain_low + mid + high * gain_high


def _norm(sig):
    m = np.max(np.abs(sig))
    return sig / m if m > 0 else sig


def _write_wav(path, sig, normalize):
    """Writes a 16-bit WAV. normalize=True: stem at full level; False: keeps the fader volume."""
    if normalize:
        sig = _norm(sig)
    else:
        m = np.max(np.abs(sig))
        if m > 0.98:
            sig = sig / m * 0.98
    wavfile.write(path, 44100, np.int16(np.clip(sig, -1.0, 1.0) * 32767))


# ---------------------------------------------------------------------------
# Prompt: keyword recognition
# ---------------------------------------------------------------------------
# Slovene keywords are intentionally supported as aliases (accents are stripped before matching).
_SOFT_WORDS = r"(?:soft|warm|mehek|mehki|topel|topli|linndrum|linn)"
_HARD_WORDS = r"(?:hard|punchy|club|klubski|oster|ostri|trd|trdi)"
_FILLER_WORDS = r"(?:[\s/,&+\-]+(?:soft|warm|analog|analogue|80s|and|in|mehek|mehki|topel|topli|hard|punchy|club))*"
_NOTES = {"c": 3, "d": 5, "e": 7, "f": 8, "g": 10, "a": 12, "b": 14}   # semitones above the A (below)


def parse_prompt(prompt):
    """Reads BPM, style, scale, root note and kick character from the text."""
    t = unicodedata.normalize("NFKD", str(prompt or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    r = {"bpm": None, "style": None, "scale": None, "key_offset": None, "key_name": "A",
         "kick": None, "warnings": []}

    m = re.search(r"\b(\d{2,3})\s*bpm\b|\bbpm\s*[:=]?\s*(\d{2,3})\b", t)
    if m:
        r["bpm"] = float(m.group(1) or m.group(2))

    mt = re.search(r"\bmodern[\s\-]*talking\b", t)
    ah = re.search(r"\bafro[\s\-]*house\b", t)
    if mt and ah:
        r["warnings"].append("two styles in the prompt - the first one is used")
        r["style"] = "modern_talking" if mt.start() < ah.start() else "afro_house"
    elif mt:
        r["style"] = "modern_talking"
    elif ah:
        r["style"] = "afro_house"

    major = re.search(r"\b(?:major|dur|durska|durski)\b", t)
    minor = re.search(r"\b(?:minor|mol|molova|molovska)\b", t)
    if major and minor:
        r["warnings"].append("both major and minor given - the default scale is kept")
    elif major or minor:
        r["scale"] = "major" if major else "minor"
        k = re.search(r"(?<![\w#])([a-g])(#|b|[\s\-]+sharp|[\s\-]+flat)?[\s\-]*"
                      r"(?:major|minor|dur|durska|mol|molova|molovska)\b", t)
        if k:
            accidental = (k.group(2) or "").strip(" -")
            shift = 1 if accidental in ("#", "sharp") else -1 if accidental in ("b", "flat") else 0
            semitone = (_NOTES[k.group(1)] + shift) % 12
            r["key_offset"] = semitone if semitone <= 6 else semitone - 12      # stays in the same register
            r["key_name"] = k.group(1).upper() + ("#" if shift > 0 else "b" if shift < 0 else "")

    soft = re.search(rf"\b{_SOFT_WORDS}\b{_FILLER_WORDS}[\s\-]+(?:kick|boben)\b", t)
    hard = re.search(rf"\b{_HARD_WORDS}\b{_FILLER_WORDS}[\s\-]+(?:kick|boben)\b", t)
    if soft and hard:
        r["warnings"].append("both soft and hard kick given - the slider applies")
    elif soft:
        r["kick"] = "soft"
    elif hard:
        r["kick"] = "hard"
    return r


# ---------------------------------------------------------------------------
# Synthesis building blocks
# ---------------------------------------------------------------------------
def _make_kick(punch, fs):
    """0 = warm, soft 80s kick; 50 = original kick; 100 = sharp club hit."""
    p = float(np.clip(punch, 0.0, 100.0)) / 100.0
    w = max(0.0, 0.5 - p) * 2.0          # "warm" amount
    h = max(0.0, p - 0.5) * 2.0          # "club" amount

    def blend(warm, base, club):
        return base + (warm - base) * w + (club - base) * h

    duration = blend(0.24, 0.18, 0.18)
    f_end = blend(55.0, 50.0, 48.0)
    f_start = blend(130.0, 280.0, 430.0)
    t = np.linspace(0, duration, int(fs * duration), endpoint=False)
    f = f_end + (f_start - f_end) * np.exp(-blend(28.0, 55.0, 75.0) * t)
    phase = 2.0 * np.pi * np.cumsum(f) / fs
    kick = np.sin(phase) * np.exp(-blend(11.0, 14.0, 13.0) * t)

    if w > 0:
        kick = kick + 0.18 * w * np.sin(2.0 * phase) * np.exp(-30.0 * t)     # analog warmth
        kick = (1.0 - w) * kick + w * np.tanh(1.6 * kick) / np.tanh(1.6)
        kick = (1.0 - w) * kick + w * butter_filter(kick, 900.0, fs, "low", order=2)
        n = max(1, int(fs * 0.007 * w))
        kick[:n] *= np.sin(np.linspace(0, np.pi / 2, n)) ** 2                # soft attack
    if h > 0:
        kick = (1.0 - h) * kick + h * np.tanh(4.0 * kick) / np.tanh(4.0)     # saturation
        click_noise = np.random.RandomState(909).uniform(-1, 1, len(t))
        click = butter_filter(click_noise, 2500.0, fs, "high", order=2) * np.exp(-600.0 * t)
        kick = kick + 0.75 * h * click

    tail = int(fs * 0.008)
    kick[-tail:] *= np.linspace(1.0, 1.0 - max(w, h), tail)                  # no click at the end
    return kick


def _insert(track, position, sample):
    end = min(len(track), position + len(sample))
    if end > position:
        track[position:end] = sample[:end - position]


def _sidechain(total, hits, beat_len, depth, fs):
    """Volume envelope: drops to (1 - depth) on every kick hit and recovers."""
    envelope = np.ones(total)
    if depth <= 0:
        return envelope
    attack = int(fs * 0.003)
    release = int(beat_len * 0.75)
    x = np.linspace(0.0, 1.0, release - attack)
    shape = np.concatenate([
        np.linspace(1.0, 1.0 - depth, attack, endpoint=False),
        1.0 - depth * (1.0 - x * x * (3.0 - 2.0 * x)),
    ])
    for start in hits:
        _insert(envelope, start, shape)
    return envelope


# Patterns in 16th notes within one bar (synth: in 8th notes)
_STYLES = {
    None: dict(name="80s Eurodisco", hat={2: 1.0, 6: 1.0, 10: 1.0, 14: 1.0}, perc=(3, 7, 11, 15),
               bass=(1, 2, 3, 5, 6, 7, 9, 10, 11, 13, 14, 15), synth=(0, 2, 3, 4, 6, 7),
               snare_decay=24.0, echo=((1.5, 0.38),), bell=0.0),
    "modern_talking": dict(name="Modern Talking style", hat={2: 1.0, 6: 1.0, 10: 1.0, 14: 1.0},
                           perc=(3, 7, 11, 15), bass=(1, 2, 3, 5, 6, 7, 9, 10, 11, 13, 14, 15),
                           synth=(0, 2, 3, 4, 6, 7), snare_decay=10.0,
                           echo=((3.0, 0.38), (6.0, 0.17)), bell=0.35),
    "afro_house": dict(name="Afro House style",
                       hat={1: 0.35, 2: 1.0, 3: 0.45, 5: 0.35, 6: 1.0, 7: 0.45,
                            9: 0.35, 10: 1.0, 11: 0.45, 13: 0.35, 14: 1.0, 15: 0.45},
                       perc=(3, 6, 10, 11, 14), bass=(3, 6, 7, 10, 11, 14), synth=(0, 3, 5, 6),
                       snare_decay=30.0, echo=((3.0, 0.30),), bell=0.0),
}


def generate_eurodisco_track(prompt, duration_seconds, vol_kick, vol_snare, vol_hat, vol_perc,
                             vol_bass, vol_synth, vol_master, eq_low, eq_high, ai_seed,
                             normalize_stems=True, cfg_scale=1.0, kick_punch=50.0,
                             variation=0.0, tempo_bpm=120.0):
    fs = 44100

    try:
        seed = int(ai_seed)
    except (ValueError, TypeError, OverflowError):
        seed = 777
    rng = np.random.RandomState(seed % 2**32)
    rng_var = np.random.RandomState((seed + 1009) % 2**32)   # separate: the base melody stays the same

    # --- prompt + sliders ---
    info = parse_prompt(prompt)
    style_def = _STYLES[info["style"]]
    requested_bpm = info["bpm"] if info["bpm"] is not None else float(tempo_bpm)
    bpm = float(np.clip(requested_bpm, 100.0, 145.0))
    if bpm != requested_bpm:
        info["warnings"].append(f"BPM limited to {bpm:g} (range 100-145)")
    punch = float(kick_punch)
    if info["kick"] == "soft":
        punch = min(punch, 15.0)
    elif info["kick"] == "hard":
        punch = max(punch, 85.0)
    c = (float(np.clip(cfg_scale, 1.0, 10.0)) - 1.0) / 9.0      # 0..1
    var = float(np.clip(variation, 0.0, 100.0)) / 100.0

    # --- time grid: all positions from the same (non-integer) 16th note, no accumulated drift ---
    s16 = fs * 15.0 / bpm
    beat = 4.0 * s16
    bars = max(2, 2 * int(round(float(duration_seconds) * bpm / 480.0)))
    num_16ths = bars * 16
    total_samples = int(round(num_16ths * s16))

    def pos(step):
        return int(round(step * s16))

    len_16th = int(s16)
    len_8th = int(2 * s16)
    speed = bpm / 120.0                # note envelopes get shorter along with the tempo

    trk_kick, trk_snare, trk_hat, trk_perc, trk_bass, trk_synth = (np.zeros(total_samples) for _ in range(6))

    gain = lambda v: (float(v) / 100.0) ** 2
    g_kick, g_snare, g_hat, g_perc, g_bass, g_synth = map(
        gain, (vol_kick, vol_snare, vol_hat, vol_perc, vol_bass, vol_synth))
    g_master = float(vol_master) / 100.0

    # --- drum samples ---
    kick = _make_kick(punch, fs)

    t_sn = np.linspace(0, 0.22, int(fs * 0.22), endpoint=False)
    snare = (rng.rand(len(t_sn)) * 2 - 1) * np.exp(-style_def["snare_decay"] * t_sn) * 0.35
    if info["style"] == "modern_talking":                # "gated" 80s snare
        tail = int(fs * 0.012)
        snare[-tail:] *= np.linspace(1.0, 0.0, tail)

    t_h = np.linspace(0, 0.04, int(fs * 0.04), endpoint=False)
    hat = (rng.rand(len(t_h)) * 2 - 1) * np.exp(-65.0 * t_h) * 0.28

    t_p = np.linspace(0, 0.06, int(fs * 0.06), endpoint=False)
    perc = np.sin(2 * np.pi * 900.0 * t_p) * np.exp(-50.0 * t_p) * 0.22

    kick_hits = [pos(k) for k in range(0, num_16ths, 4)]
    for start in kick_hits:
        _insert(trk_kick, start, kick)
    for k in range(num_16ths):
        step = k % 16
        if step in (4, 12):
            _insert(trk_snare, pos(k), snare)
        if step in style_def["hat"]:
            _insert(trk_hat, pos(k), hat * style_def["hat"][step])
        if step in style_def["perc"]:
            _insert(trk_perc, pos(k), perc ** 2)

    # --- scale ---
    if info["scale"] is None or (info["scale"] == "minor" and not info["key_offset"]):
        lead_freqs = [440.0, 493.88, 523.25, 587.33, 659.25, 698.46, 783.99, 880.0]
        bass_freqs = [110.0, 130.81, 146.83, 164.81, 196.00, 220.0]
    else:
        is_major = info["scale"] == "major"
        root = 2.0 ** ((info["key_offset"] or 0) / 12.0)
        lead_freqs = [440.0 * root * 2.0 ** (s / 12.0)
                      for s in ((0, 2, 4, 5, 7, 9, 11, 12) if is_major else (0, 2, 3, 5, 7, 8, 10, 12))]
        bass_freqs = [110.0 * root * 2.0 ** (s / 12.0)
                      for s in ((0, 4, 5, 7, 9, 12) if is_major else (0, 3, 5, 7, 10, 12))]
    phrase = [int(rng.uniform(0, len(lead_freqs))) for _ in range(8)]       # scale degrees
    bass_line = [bass_freqs[int(rng.uniform(0, len(bass_freqs)))] for _ in range(4)]

    # --- bass (CFG adds harmonics) ---
    t_b = np.linspace(0, len_16th / fs, len_16th, endpoint=False)
    env_b = np.exp(-18.0 * speed * t_b)
    pluck = np.exp(-10.0 * speed * t_b)
    edge = np.minimum(1.0, np.arange(len_16th)[::-1] / (fs * 0.002))      # 2 ms fade-out
    for k in range(num_16ths):
        if k % 16 not in style_def["bass"]:
            continue
        f0 = bass_line[(k // 16) % len(bass_line)]
        f = f0 * 2.0 if k % 2 == 1 else f0
        tone = np.sin(2 * np.pi * f * t_b)
        if c > 0:
            harm = sum(a * np.sin(2 * np.pi * n * f * t_b)
                       for n, a in ((2, 0.60), (3, 0.42), (4, 0.30), (5, 0.20), (6, 0.14)))
            tone = (tone + c * harm * pluck) * (1.0 - c + c * edge)
        _insert(trk_bass, pos(k), tone * env_b * 0.45)

    # --- synth: melody ---
    num_8ths = bars * 8
    notes = {i: phrase[i % 8] for i in range(num_8ths) if i % 8 in style_def["synth"]}
    if var > 0:      # change some notes in the 2nd half of the loop (they stay in the scale)
        candidates = [i for i in notes if i >= num_8ths // 2]
        order = rng_var.permutation(len(candidates))
        choices = rng_var.rand(len(candidates))
        count = max(1, int(round(var * len(candidates))))
        for j in order[:count]:
            i = candidates[j]
            options = [notes[i] + d for d in (-2, -1, 1, 2) if 0 <= notes[i] + d < len(lead_freqs)]
            notes[i] = options[int(choices[j] * len(options))]

    t_s = np.linspace(0, len_8th / fs, len_8th, endpoint=False)
    env_s = np.sin(np.linspace(0, np.pi, len_8th)) * np.exp(-2.5 * speed * t_s)
    detune = 1.005 + 0.007 * var
    bell_amount = 0.65 * c + style_def["bell"]
    bell_env = (np.exp(-7.0 * speed * t_s)
                * np.minimum(1.0, np.arange(len_8th) / (fs * 0.002))
                * np.minimum(1.0, np.arange(len_8th)[::-1] / (fs * 0.008)))
    for i, degree in notes.items():
        f = lead_freqs[degree]
        o1 = 2.0 * (t_s * f % 1.0) - 1.0
        o2 = 2.0 * (t_s * (f * detune) % 1.0) - 1.0
        voice = (o1 + o2) * 0.5 * env_s
        if bell_amount > 0:       # FM bell (3.5 : 1 ratio)
            modulator = 2.2 * np.exp(-9.0 * t_s) * np.sin(2 * np.pi * 3.5 * f * t_s)
            voice = voice + bell_amount * np.sin(2 * np.pi * f * t_s + modulator) * bell_env
        _insert(trk_synth, pos(2 * i), voice * 0.24)

    # --- chorus (one cycle per bar, circular -> seamless loop) ---
    if var > 0:
        n = np.arange(total_samples, dtype=float)
        delay = fs * (0.012 + 0.004 * np.sin(2 * np.pi * bars * n / total_samples))
        wet = np.interp((n - delay) % total_samples, np.arange(total_samples + 1),
                        np.append(trk_synth, trk_synth[0]))
        trk_synth = trk_synth + 0.6 * var * wet

    # --- tempo-synced 80s echo (the tail wraps around to the start of the loop) ---
    dry = trk_synth
    trk_synth = np.copy(dry)
    for sixteenths, level in style_def["echo"]:
        trk_synth += np.roll(dry, pos(sixteenths)) * level

    # --- sidechain pumping (CFG) ---
    pump_bass = _sidechain(total_samples, kick_hits, beat, 0.85 * c, fs)
    pump_synth = _sidechain(total_samples, kick_hits, beat, 0.70 * c, fs)

    kick_st = _norm(trk_kick) * g_kick
    snare_st = _norm(trk_snare) * g_snare
    hat_st = _norm(trk_hat) * g_hat
    perc_st = _norm(trk_perc) * g_perc
    bass_st = _norm(trk_bass) * g_bass * pump_bass
    synth_st = _norm(trk_synth) * g_synth * pump_synth

    mix = (kick_st + snare_st + hat_st + perc_st + bass_st + synth_st) * g_master
    mix = apply_master_eq(mix, fs, eq_low, eq_high)
    m = np.max(np.abs(mix))
    if m > 0.98:
        mix = mix / m * 0.98

    stems = [apply_master_eq(s, fs, eq_low, eq_high)
             for s in (kick_st, snare_st, hat_st, perc_st, bass_st, synth_st)]

    ts = int(time.time())
    names = ["self_disco_kick", "self_disco_snare", "self_disco_hat",
             "self_disco_perc", "self_eurodisco_bas", "self_eurodisco_synth"]
    paths = [os.path.join(PROJECT_DIR, f"{n}_{ts}.wav") for n in names]
    mix_path = os.path.join(PROJECT_DIR, f"self_eurodisco_polni_miks_{ts}.wav")

    for path, s in zip(paths, stems):
        _write_wav(path, s, bool(normalize_stems))
    wavfile.write(mix_path, fs, np.int16(np.clip(mix, -1.0, 1.0) * 32767))

    try:
        with open(MATRIX_TXT_PATH, "w", encoding="utf-8") as f:
            f.write("\n".join(os.path.abspath(p) for p in paths))
        shutil.copy2(mix_path, MATRIX_WAV_PATH)
    except Exception as e:
        print(f"🚨 [MATRIX] {e}")

    key_label = ""
    if info["scale"]:
        key_label = f" | {info['key_name']} {info['scale']}"
    style_label = f"{style_def['name']} - {bpm:g} BPM{key_label} - Master EQ Active (AI Seed: {seed})"
    status = (f"✅ Mixed! Mouse Chord (right + left click) imports all 6 stems into Ableton.\n"
              f"⏱️ Set Ableton to {bpm:g} BPM: {bars} bars = {total_samples / fs:.3f} s | "
              f"CFG {1 + 9 * c:.1f} | Kick Punch {punch:.0f}% | Variation {var * 100:.0f}%")
    if info["kick"]:
        status += f"\n📝 The prompt sets a {info['kick']} kick."
    if info["bpm"] is not None:
        status += "\n📝 BPM from the prompt takes priority over the slider."
    if info["warnings"]:
        status += "\n⚠️ " + "; ".join(info["warnings"])
    return (*paths, mix_path, style_label, status, *paths, mix_path)


# ---------------------------------------------------------------------------
# Gradio
# ---------------------------------------------------------------------------
CSS = "body, .gradio-container { background-color: #0b0c10 !important; color: #c5c6c7 !important; }"


def build_ui():
    with gr.Blocks(title="AI Eurodisco Mixer & EQ") as ui:
        gr.Markdown("<h1 style='text-align:center;color:#ff007f;'>🎛 AI EURODISCO MIXER & EQ</h1>")

        with gr.Row():
            hw = [gr.Textbox(label=l, value=v) for l, v in (
                ("💻 CPU", "0%"), ("🌡️ Temp", "N/A"), ("⚡ GPU", "N/A"),
                ("🔥 GPU Temp", "N/A"), ("💾 VRAM", "N/A"), ("🧠 RAM", "0/0 GB"))]
            btn_hw = gr.Button("🔄")
        btn_hw.click(fn=get_hardware_stats, outputs=hw)
        gr.Timer(value=3).tick(fn=get_hardware_stats, outputs=hw)

        gr.Markdown("⚡ *Mouse Chord (Right + Left click) imports **all 6 separate stems** into Ableton at once!*")

        with gr.Row():
            with gr.Column():
                style_box = gr.Textbox(label="🎲 CURRENT ARRANGEMENT STYLE", value="Click the button...",
                                       interactive=False)
                prompt = gr.Textbox(label="Notes (Prompt)", value="Authentic Melodic Eurodisco",
                                    info="E.g.: Modern Talking, Afro House, soft/warm kick, punchy kick, "
                                         "C major, A minor, 128 bpm")
                duration = gr.Slider(4.0, 16.0, step=4.0, value=8.0,
                                     label="Loop length (approx. seconds, rounded to an even number of bars)")
                seed = gr.Number(value=777, label="🔮 MASTER AI SEED")

                gr.Markdown("### 🧠 GENERATOR")
                bpm = gr.Slider(100, 145, step=1, value=120, label="⏱️ TEMPO (BPM)")
                cfg = gr.Slider(1.0, 10.0, step=0.5, value=1.0,
                                label="🧲 GUIDANCE SCALE / CFG (pumping, harmonics, bell)")
                punch = gr.Slider(0, 100, step=5, value=50,
                                  label="👊 KICK PUNCH / WARMTH (0 = warm, 100 = club)")
                variation = gr.Slider(0, 100, step=5, value=0,
                                      label="🌡️ MELODIC VARIATION / TEMPERATURE (%)")

                gr.Markdown("### 🎚️ CHANNEL VOLUME FADERS")
                v_kick = gr.Slider(0, 100, step=5, value=95, label="🥁 1. KICK VOL (%)")
                v_snare = gr.Slider(0, 100, step=5, value=70, label="💥 2. SNARE VOL (%)")
                v_hat = gr.Slider(0, 100, step=5, value=65, label="🎩 3. HI-HATS VOL (%)")
                v_perc = gr.Slider(0, 100, step=5, value=60, label="🔔 4. COWBELL VOL (%)")
                v_bass = gr.Slider(0, 100, step=5, value=85, label="🎸 5. SYNTH BASS VOL (%)")
                v_synth = gr.Slider(0, 100, step=5, value=75, label="🎹 6. SYNTH LEAD VOL (%)")

                gr.Markdown("### 🎛 MASTER STRIP (VOLUME + EQ)")
                v_master = gr.Slider(0, 100, step=5, value=90, label="🚀 OVERALL MASTER MIX VOLUME (%)")
                eq_low = gr.Slider(-12, 12, step=1, value=3, label="🎚️ MASTER BASS EQ (below 300 Hz) dB")
                eq_high = gr.Slider(-12, 12, step=1, value=4, label="🎚️ MASTER TREBLE EQ (above 4000 Hz) dB")
                norm = gr.Checkbox(value=True, label="Normalize stems to full level "
                                                     "(off: faders also affect the exported stems)")
                btn = gr.Button("🔥 MIX AND APPLY MASTER EQ", variant="primary")

            with gr.Column():
                gr.Markdown("### 📥 STUDIO STEMS (WAV)")
                track_labels = ["1. KICK", "2. SNARE & CLAP", "3. HI-HATS", "4. COWBELL",
                                "5. SYNTH BASS", "6. SYNTH LEAD", "7. FULL MIX"]
                audio, files = [], []
                for label in track_labels:
                    audio.append(gr.Audio(label=f"{label} (WAV)", type="filepath"))
                    files.append(gr.File(label=f"Download {label}", type="filepath"))
                status = gr.Textbox(label="STATUS", value="Waiting to generate...", lines=4,
                                    interactive=False)

        btn.click(
            fn=generate_eurodisco_track,
            inputs=[prompt, duration, v_kick, v_snare, v_hat, v_perc, v_bass, v_synth,
                    v_master, eq_low, eq_high, seed, norm, cfg, punch, variation, bpm],
            outputs=[*audio, style_box, status, *files],
        )
    return ui


if __name__ == "__main__":
    threading.Thread(target=mouse_chord_loop, daemon=True).start()
    threading.Thread(target=monitor_loop, daemon=True).start()
    ui = build_ui()
    kw = dict(server_name="127.0.0.1", server_port=7860, inbrowser=True, share=False,
              show_error=True, allowed_paths=[PROJECT_DIR, MATRIX_DIR])
    try:
        ui.launch(css=CSS, **kw)          # Gradio 6
    except TypeError:
        ui.launch(**kw)                   # older Gradio (no css in launch)
