"""
AI Eurodisco Mixer & EQ  -  samostojna različica (brez drugih zavihkov)

Potrebuje samo: numpy, scipy, gradio  (opcijsko: psutil za CPU/RAM, pywin32 za Mouse Chord)

Generator:
  CFG 1-10          sidechain pumping, harmoniki basa, zvoncast (bell) lead
  Kick Punch 0-100  0 = topel LinnDrum slog, 50 = prvotni kick, 100 = klubski
  Variation 0-100   spremembe melodije v 2. polovici zanke + detune/chorus
  BPM 100-145       zanka je vedno celo (sodo) stevilo 4/4 taktov
  Prompt            "128 bpm", "Modern Talking", "Afro House", "soft/warm kick",
                    "hard/punchy kick", "major/minor", "dur/mol", "F# minor", "C dur"
Zagon:  D:\\ultimate-rvc\\.venv\\Scripts\\python.exe eurodisco_mixer.py
Odpre se na http://127.0.0.1:7860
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
# Mape (po potrebi spremeni; lahko tudi prek okoljskih spremenljivk)
# ---------------------------------------------------------------------------
MAPA_PROJEKTA = os.environ.get("EURO_OUT", "D:\\SELF_MUSIC AI")            # tu so WAV stezice
MAPA_MATRICE = os.environ.get("EURO_MATRIX", "C:\\stable-audio-studio")    # tu je seznam za Mouse Chord
POT_MATRICE_TXT = os.path.join(MAPA_MATRICE, "zadnji_studio_zvok.txt")
POT_MATRICE_WAV = os.path.join(MAPA_MATRICE, "zadnji_studio_zvok.wav")

os.makedirs(MAPA_PROJEKTA, exist_ok=True)
os.makedirs(MAPA_MATRICE, exist_ok=True)

IS_WIN = os.name == "nt"
try:
    import win32clipboard
    import win32con
    PYWIN32 = True
except ImportError:
    PYWIN32 = False


# ---------------------------------------------------------------------------
# Mouse Chord: desni + levi klik -> vseh 6 stezic v odlozisce + Ctrl+V (Ableton)
# ---------------------------------------------------------------------------
def _ctrl_v():
    u = ctypes.windll.user32
    u.keybd_event(0x11, 0, 0, 0)
    u.keybd_event(0x56, 0, 0, 0)
    u.keybd_event(0x56, 0, 2, 0)
    u.keybd_event(0x11, 0, 2, 0)


def _datoteke_v_odlozisce(poti):
    """Postavi seznam datotek v odlozisce kot CF_HDROP (kot Explorer 'Copy')."""
    from ctypes import wintypes

    dropfiles = struct.pack("<IiiII", 20, 0, 0, 0, 1)  # pFiles, pt.x, pt.y, fNC, fWide
    telo = b"".join(p.encode("utf-16-le") + b"\x00\x00" for p in poti) + b"\x00\x00"
    data = dropfiles + telo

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
        raise MemoryError("GlobalAlloc ni uspel")
    ptr = k32.GlobalLock(h)
    if not ptr:
        k32.GlobalFree(h)
        raise MemoryError("GlobalLock ni uspel")
    ctypes.memmove(ptr, data, len(data))
    k32.GlobalUnlock(h)

    odprto = predano = False
    try:
        win32clipboard.OpenClipboard()
        odprto = True
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardData(win32con.CF_HDROP, h)
        predano = True
    finally:
        if odprto:
            win32clipboard.CloseClipboard()
        if not predano:
            k32.GlobalFree(h)


def mouse_chord_zanka():
    if not IS_WIN:
        return
    if not PYWIN32:
        print("⚠️ [MOUSE CHORD] pywin32 ni nameščen - Mouse Chord je izklopljen.")
        return
    print("📢 [MOUSE CHORD] Aktiven: drži DESNI klik + klikni LEVI klik.")
    user32 = ctypes.windll.user32
    levi_prej = False
    zadnji = 0.0
    while True:
        try:
            time.sleep(0.01)
            desni = user32.GetAsyncKeyState(0x02) & 0x8000
            levi = user32.GetAsyncKeyState(0x01) & 0x8000
            if not desni:
                levi_prej = False
                continue
            if levi and not levi_prej:
                levi_prej = True
                now = time.time()
                if now - zadnji < 0.4:
                    continue
                zadnji = now
                if not os.path.exists(POT_MATRICE_TXT):
                    print("⚠️ [MOUSE CHORD] Najprej zmešaj zvok.")
                    continue
                with open(POT_MATRICE_TXT, "r", encoding="utf-8") as f:
                    poti = [os.path.abspath(l.strip()) for l in f if l.strip()]
                poti = [p for p in poti if os.path.exists(p)]
                if not poti:
                    print("⚠️ [MOUSE CHORD] Datoteke ne obstajajo več.")
                    continue
                print(f"🖱️ [MOUSE CHORD] {len(poti)} datotek -> odlozisce")
                user32.mouse_event(0x0004, 0, 0, 0, 0)  # spusti levi gumb
                time.sleep(0.02)
                try:
                    _datoteke_v_odlozisce(poti)
                    _ctrl_v()
                    print("⚡ [MOUSE CHORD] Izmet v Ableton uspel!")
                except Exception as e:
                    print(f"🚨 [MOUSE CHORD] Napaka: {e}")
            elif not levi:
                levi_prej = False
        except Exception as e:
            print(f"🚨 [MOUSE CHORD] Napaka zanke: {e}")
            time.sleep(0.5)


# ---------------------------------------------------------------------------
# Hardware monitor (brez torch)
# ---------------------------------------------------------------------------
ZADNJA = {"cpu": "0%", "temp": "N/A", "gpu": "N/A", "gtemp": "N/A", "vram": "N/A", "ram": "0/0 GB"}


def monitor_zanka():
    try:
        import psutil
    except ImportError:
        psutil = None
    gpu_ok = True
    while True:
        try:
            if psutil:
                ZADNJA["cpu"] = f"{psutil.cpu_percent(interval=0.2):.1f}%"
                r = psutil.virtual_memory()
                ZADNJA["ram"] = f"{r.used / 1024**3:.1f}/{r.total / 1024**3:.1f} GB"
            if gpu_ok:
                try:
                    out = subprocess.check_output(
                        ["nvidia-smi", "--query-gpu=temperature.gpu,utilization.gpu,memory.used,memory.total",
                         "--format=csv,noheader,nounits"],
                        text=True, timeout=3, creationflags=0x08000000 if IS_WIN else 0,
                    ).strip().splitlines()[0]
                    d = [x.strip() for x in out.split(",")]
                    ZADNJA.update(gtemp=f"{d[0]} °C", gpu=f"{d[1]}%", vram=f"{d[2]}/{d[3]} MB")
                except Exception:
                    gpu_ok = False
        except Exception:
            pass
        time.sleep(1.0)


def pridobi_strojno():
    return ZADNJA["cpu"], ZADNJA["temp"], ZADNJA["gpu"], ZADNJA["gtemp"], ZADNJA["vram"], ZADNJA["ram"]


# ---------------------------------------------------------------------------
# DSP: master EQ + generator
# ---------------------------------------------------------------------------
def butter_filter(sig, cutoff, fs, btype, order=1):
    b, a = butter(order, cutoff / (0.5 * fs), btype=btype, analog=False)
    return lfilter(b, a, sig)


def uveljavi_master_eq(sig, fs, db_low, db_high):
    if np.max(np.abs(sig)) == 0:
        return sig
    f_low = 10.0 ** (float(db_low) / 20.0)
    f_high = 10.0 ** (float(db_high) / 20.0)
    nizki = butter_filter(sig, 300.0, fs, "low")
    visoki = butter_filter(sig, 4000.0, fs, "high")
    b, a = butter(1, [300.0 / (0.5 * fs), 4000.0 / (0.5 * fs)], btype="bandpass", analog=False)
    srednji = lfilter(b, a, sig)
    return nizki * f_low + srednji + visoki * f_high


def _norm(sig):
    m = np.max(np.abs(sig))
    return sig / m if m > 0 else sig


def _zapisi(pot, sig, normiraj):
    """Zapise 16-bit WAV. normiraj=True: stezica na polno jakost; False: ohrani glasnost faderja."""
    if normiraj:
        sig = _norm(sig)
    else:
        m = np.max(np.abs(sig))
        if m > 0.98:
            sig = sig / m * 0.98
    wavfile.write(pot, 44100, np.int16(np.clip(sig, -1.0, 1.0) * 32767))


# ---------------------------------------------------------------------------
# Prompt: prepoznavanje kljucnih besed
# ---------------------------------------------------------------------------
_MEHKE = r"(?:soft|warm|mehek|mehki|topel|topli|linndrum|linn)"
_TRDE = r"(?:hard|punchy|club|klubski|oster|ostri|trd|trdi)"
_VMES = r"(?:[\s/,&+\-]+(?:soft|warm|analog|analogue|80s|and|in|mehek|mehki|topel|topli|hard|punchy|club))*"
_TONI = {"c": 3, "d": 5, "e": 7, "f": 8, "g": 10, "a": 12, "b": 14}   # poltoni nad A (spodaj)


def analiziraj_prompt(prompt):
    """Iz besedila prebere BPM, slog, lestvico, osnovni ton in znacaj kicka."""
    t = unicodedata.normalize("NFKD", str(prompt or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    r = {"bpm": None, "stil": None, "lestvica": None, "ton": None, "ime_tona": "A",
         "kick": None, "opozorila": []}

    m = re.search(r"\b(\d{2,3})\s*bpm\b|\bbpm\s*[:=]?\s*(\d{2,3})\b", t)
    if m:
        r["bpm"] = float(m.group(1) or m.group(2))

    mt = re.search(r"\bmodern[\s\-]*talking\b", t)
    ah = re.search(r"\bafro[\s\-]*house\b", t)
    if mt and ah:
        r["opozorila"].append("dva sloga v promptu - uporabljen je prvi")
        r["stil"] = "modern_talking" if mt.start() < ah.start() else "afro_house"
    elif mt:
        r["stil"] = "modern_talking"
    elif ah:
        r["stil"] = "afro_house"

    dur = re.search(r"\b(?:major|dur|durska|durski)\b", t)
    mol = re.search(r"\b(?:minor|mol|molova|molovska)\b", t)
    if dur and mol:
        r["opozorila"].append("major in minor hkrati - lestvica ostane privzeta")
    elif dur or mol:
        r["lestvica"] = "major" if dur else "minor"
        k = re.search(r"(?<![\w#])([a-g])(#|b|[\s\-]+sharp|[\s\-]+flat)?[\s\-]*"
                      r"(?:major|minor|dur|durska|mol|molova|molovska)\b", t)
        if k:
            znak = (k.group(2) or "").strip(" -")
            premik = 1 if znak in ("#", "sharp") else -1 if znak in ("b", "flat") else 0
            polton = (_TONI[k.group(1)] + premik) % 12
            r["ton"] = polton if polton <= 6 else polton - 12          # ostane v istem registru
            r["ime_tona"] = k.group(1).upper() + ("#" if premik > 0 else "b" if premik < 0 else "")

    mehek = re.search(rf"\b{_MEHKE}\b{_VMES}[\s\-]+(?:kick|boben)\b", t)
    trd = re.search(rf"\b{_TRDE}\b{_VMES}[\s\-]+(?:kick|boben)\b", t)
    if mehek and trd:
        r["opozorila"].append("mehek in trd kick hkrati - velja drsnik")
    elif mehek:
        r["kick"] = "mehek"
    elif trd:
        r["kick"] = "trd"
    return r


# ---------------------------------------------------------------------------
# Gradniki sinteze
# ---------------------------------------------------------------------------
def _naredi_kick(punch, fs):
    """0 = topel, mehak 80s kick; 50 = prvotni kick; 100 = oster klubski udarec."""
    p = float(np.clip(punch, 0.0, 100.0)) / 100.0
    w = max(0.0, 0.5 - p) * 2.0          # delez "toplo"
    h = max(0.0, p - 0.5) * 2.0          # delez "klub"

    def mes(toplo, osnova, klub):
        return osnova + (toplo - osnova) * w + (klub - osnova) * h

    trajanje = mes(0.24, 0.18, 0.18)
    f_dol = mes(55.0, 50.0, 48.0)
    f_gor = mes(130.0, 280.0, 430.0)
    t = np.linspace(0, trajanje, int(fs * trajanje), endpoint=False)
    f = f_dol + (f_gor - f_dol) * np.exp(-mes(28.0, 55.0, 75.0) * t)
    faza = 2.0 * np.pi * np.cumsum(f) / fs
    kick = np.sin(faza) * np.exp(-mes(11.0, 14.0, 13.0) * t)

    if w > 0:
        kick = kick + 0.18 * w * np.sin(2.0 * faza) * np.exp(-30.0 * t)      # analogna toplina
        kick = (1.0 - w) * kick + w * np.tanh(1.6 * kick) / np.tanh(1.6)
        kick = (1.0 - w) * kick + w * butter_filter(kick, 900.0, fs, "low", order=2)
        n = max(1, int(fs * 0.007 * w))
        kick[:n] *= np.sin(np.linspace(0, np.pi / 2, n)) ** 2                # mehak napad
    if h > 0:
        kick = (1.0 - h) * kick + h * np.tanh(4.0 * kick) / np.tanh(4.0)     # zasicenje
        sum_klik = np.random.RandomState(909).uniform(-1, 1, len(t))
        klik = butter_filter(sum_klik, 2500.0, fs, "high", order=2) * np.exp(-600.0 * t)
        kick = kick + 0.75 * h * klik

    rep = int(fs * 0.008)
    kick[-rep:] *= np.linspace(1.0, 1.0 - max(w, h), rep)                    # brez klika na koncu
    return kick


def _vstavi(steza, pozicija, vzorec):
    konec = min(len(steza), pozicija + len(vzorec))
    if konec > pozicija:
        steza[pozicija:konec] = vzorec[:konec - pozicija]


def _sidechain(skupno, udarci, dolzina_dobe, globina, fs):
    """Ovojnica glasnosti: ob vsakem udarcu kicka pade na (1 - globina) in se vrne."""
    ovoj = np.ones(skupno)
    if globina <= 0:
        return ovoj
    napad = int(fs * 0.003)
    spust = int(dolzina_dobe * 0.75)
    x = np.linspace(0.0, 1.0, spust - napad)
    oblika = np.concatenate([
        np.linspace(1.0, 1.0 - globina, napad, endpoint=False),
        1.0 - globina * (1.0 - x * x * (3.0 - 2.0 * x)),
    ])
    for z in udarci:
        _vstavi(ovoj, z, oblika)
    return ovoj


# Vzorci v 16-inkah znotraj enega takta (sintetizator: v osminkah)
_SLOGI = {
    None: dict(ime="80s Eurodisco", hat={2: 1.0, 6: 1.0, 10: 1.0, 14: 1.0}, perc=(3, 7, 11, 15),
               bas=(1, 2, 3, 5, 6, 7, 9, 10, 11, 13, 14, 15), synth=(0, 2, 3, 4, 6, 7),
               snare_upad=24.0, echo=((1.5, 0.38),), bell=0.0),
    "modern_talking": dict(ime="Modern Talking slog", hat={2: 1.0, 6: 1.0, 10: 1.0, 14: 1.0},
                           perc=(3, 7, 11, 15), bas=(1, 2, 3, 5, 6, 7, 9, 10, 11, 13, 14, 15),
                           synth=(0, 2, 3, 4, 6, 7), snare_upad=10.0,
                           echo=((3.0, 0.38), (6.0, 0.17)), bell=0.35),
    "afro_house": dict(ime="Afro House slog",
                       hat={1: 0.35, 2: 1.0, 3: 0.45, 5: 0.35, 6: 1.0, 7: 0.45,
                            9: 0.35, 10: 1.0, 11: 0.45, 13: 0.35, 14: 1.0, 15: 0.45},
                       perc=(3, 6, 10, 11, 14), bas=(3, 6, 7, 10, 11, 14), synth=(0, 3, 5, 6),
                       snare_upad=30.0, echo=((3.0, 0.30),), bell=0.0),
}


def generiraj_eurodisco_podlago(prompt, dolzina_sekund, vol_kick, vol_snare, vol_hat, vol_perc,
                                vol_bas, vol_synth, vol_miks_izhod, eq_low, eq_high, ai_seed,
                                normiraj_stemse=True, cfg_scale=1.0, kick_punch=50.0,
                                variacija=0.0, tempo_bpm=120.0):
    fs = 44100

    try:
        seed = int(ai_seed)
    except (ValueError, TypeError, OverflowError):
        seed = 777
    rng = np.random.RandomState(seed % 2**32)
    rng_var = np.random.RandomState((seed + 1009) % 2**32)   # loceno: osnovna melodija ostane ista

    # --- prompt + drsniki ---
    opis = analiziraj_prompt(prompt)
    slog_def = _SLOGI[opis["stil"]]
    zeljeni_bpm = opis["bpm"] if opis["bpm"] is not None else float(tempo_bpm)
    bpm = float(np.clip(zeljeni_bpm, 100.0, 145.0))
    if bpm != zeljeni_bpm:
        opis["opozorila"].append(f"BPM omejen na {bpm:g} (obseg 100-145)")
    punch = float(kick_punch)
    if opis["kick"] == "mehek":
        punch = min(punch, 15.0)
    elif opis["kick"] == "trd":
        punch = max(punch, 85.0)
    c = (float(np.clip(cfg_scale, 1.0, 10.0)) - 1.0) / 9.0      # 0..1
    var = float(np.clip(variacija, 0.0, 100.0)) / 100.0

    # --- casovna mreza: vse pozicije iz iste (necelostevilske) 16-inke, brez kopicenja zamika ---
    s16 = fs * 15.0 / bpm
    doba = 4.0 * s16
    takti = max(2, 2 * int(round(float(dolzina_sekund) * bpm / 480.0)))
    st_16 = takti * 16
    skupno = int(round(st_16 * s16))

    def poz(korak):
        return int(round(korak * s16))

    v_16 = int(s16)
    v_osmina = int(2 * s16)
    hitrost = bpm / 120.0                # ovojnice not se skrajsajo skupaj s tempom

    tr_kick, tr_snare, tr_hat, tr_perc, tr_bas, tr_synth = (np.zeros(skupno) for _ in range(6))

    g = lambda v: (float(v) / 100.0) ** 2
    g_kick, g_snare, g_hat, g_perc, g_bas, g_synth = map(
        g, (vol_kick, vol_snare, vol_hat, vol_perc, vol_bas, vol_synth))
    g_miks = float(vol_miks_izhod) / 100.0

    # --- vzorci bobnov ---
    kick = _naredi_kick(punch, fs)

    t_sn = np.linspace(0, 0.22, int(fs * 0.22), endpoint=False)
    snare = (rng.rand(len(t_sn)) * 2 - 1) * np.exp(-slog_def["snare_upad"] * t_sn) * 0.35
    if opis["stil"] == "modern_talking":                 # "gated" 80s snare
        rep = int(fs * 0.012)
        snare[-rep:] *= np.linspace(1.0, 0.0, rep)

    t_h = np.linspace(0, 0.04, int(fs * 0.04), endpoint=False)
    hat = (rng.rand(len(t_h)) * 2 - 1) * np.exp(-65.0 * t_h) * 0.28

    t_p = np.linspace(0, 0.06, int(fs * 0.06), endpoint=False)
    perc = np.sin(2 * np.pi * 900.0 * t_p) * np.exp(-50.0 * t_p) * 0.22

    udarci = [poz(k) for k in range(0, st_16, 4)]
    for z in udarci:
        _vstavi(tr_kick, z, kick)
    for k in range(st_16):
        korak = k % 16
        if korak in (4, 12):
            _vstavi(tr_snare, poz(k), snare)
        if korak in slog_def["hat"]:
            _vstavi(tr_hat, poz(k), hat * slog_def["hat"][korak])
        if korak in slog_def["perc"]:
            _vstavi(tr_perc, poz(k), perc ** 2)

    # --- lestvica ---
    if opis["lestvica"] is None or (opis["lestvica"] == "minor" and not opis["ton"]):
        lead = [440.0, 493.88, 523.25, 587.33, 659.25, 698.46, 783.99, 880.0]
        bass = [110.0, 130.81, 146.83, 164.81, 196.00, 220.0]
    else:
        durova = opis["lestvica"] == "major"
        koren = 2.0 ** ((opis["ton"] or 0) / 12.0)
        lead = [440.0 * koren * 2.0 ** (s / 12.0)
                for s in ((0, 2, 4, 5, 7, 9, 11, 12) if durova else (0, 2, 3, 5, 7, 8, 10, 12))]
        bass = [110.0 * koren * 2.0 ** (s / 12.0)
                for s in ((0, 4, 5, 7, 9, 12) if durova else (0, 3, 5, 7, 10, 12))]
    fraza = [int(rng.uniform(0, len(lead))) for _ in range(8)]       # stopnje v lestvici
    bas_linija = [bass[int(rng.uniform(0, len(bass)))] for _ in range(4)]

    # --- bas (CFG doda harmonike) ---
    t_b = np.linspace(0, v_16 / fs, v_16, endpoint=False)
    env_b = np.exp(-18.0 * hitrost * t_b)
    pluck = np.exp(-10.0 * hitrost * t_b)
    rob = np.minimum(1.0, np.arange(v_16)[::-1] / (fs * 0.002))      # 2 ms izzven
    for k in range(st_16):
        if k % 16 not in slog_def["bas"]:
            continue
        f0 = bas_linija[(k // 16) % len(bas_linija)]
        f = f0 * 2.0 if k % 2 == 1 else f0
        nota = np.sin(2 * np.pi * f * t_b)
        if c > 0:
            harm = sum(a * np.sin(2 * np.pi * n * f * t_b)
                       for n, a in ((2, 0.60), (3, 0.42), (4, 0.30), (5, 0.20), (6, 0.14)))
            nota = (nota + c * harm * pluck) * (1.0 - c + c * rob)
        _vstavi(tr_bas, poz(k), nota * env_b * 0.45)

    # --- sintetizator: melodija ---
    st_8 = takti * 8
    note = {i: fraza[i % 8] for i in range(st_8) if i % 8 in slog_def["synth"]}
    if var > 0:      # spremeni del not v drugi polovici zanke (ostanejo v lestvici)
        kandidati = [i for i in note if i >= st_8 // 2]
        vrstni_red = rng_var.permutation(len(kandidati))
        izbire = rng_var.rand(len(kandidati))
        stevilo = max(1, int(round(var * len(kandidati))))
        for j in vrstni_red[:stevilo]:
            i = kandidati[j]
            moznosti = [note[i] + d for d in (-2, -1, 1, 2) if 0 <= note[i] + d < len(lead)]
            note[i] = moznosti[int(izbire[j] * len(moznosti))]

    t_s = np.linspace(0, v_osmina / fs, v_osmina, endpoint=False)
    env_s = np.sin(np.linspace(0, np.pi, v_osmina)) * np.exp(-2.5 * hitrost * t_s)
    razglas = 1.005 + 0.007 * var
    bell_delez = 0.65 * c + slog_def["bell"]
    ovoj_bell = (np.exp(-7.0 * hitrost * t_s)
                 * np.minimum(1.0, np.arange(v_osmina) / (fs * 0.002))
                 * np.minimum(1.0, np.arange(v_osmina)[::-1] / (fs * 0.008)))
    for i, stopnja in note.items():
        f = lead[stopnja]
        o1 = 2.0 * (t_s * f % 1.0) - 1.0
        o2 = 2.0 * (t_s * (f * razglas) % 1.0) - 1.0
        glas = (o1 + o2) * 0.5 * env_s
        if bell_delez > 0:       # FM zvoncek (razmerje 3.5 : 1)
            modul = 2.2 * np.exp(-9.0 * t_s) * np.sin(2 * np.pi * 3.5 * f * t_s)
            glas = glas + bell_delez * np.sin(2 * np.pi * f * t_s + modul) * ovoj_bell
        _vstavi(tr_synth, poz(2 * i), glas * 0.24)

    # --- chorus (en cikel na takt, krozno -> zanka brez siva) ---
    if var > 0:
        n = np.arange(skupno, dtype=float)
        zakasnitev = fs * (0.012 + 0.004 * np.sin(2 * np.pi * takti * n / skupno))
        mokro = np.interp((n - zakasnitev) % skupno, np.arange(skupno + 1),
                          np.append(tr_synth, tr_synth[0]))
        tr_synth = tr_synth + 0.6 * var * mokro

    # --- tempo-sinhroni 80s echo (rep se prelije na zacetek zanke) ---
    suh = tr_synth
    tr_synth = np.copy(suh)
    for sestnajstink, jakost in slog_def["echo"]:
        tr_synth += np.roll(suh, poz(sestnajstink)) * jakost

    # --- sidechain pumping (CFG) ---
    pump_bas = _sidechain(skupno, udarci, doba, 0.85 * c, fs)
    pump_synth = _sidechain(skupno, udarci, doba, 0.70 * c, fs)

    k_st = _norm(tr_kick) * g_kick
    s_st = _norm(tr_snare) * g_snare
    h_st = _norm(tr_hat) * g_hat
    p_st = _norm(tr_perc) * g_perc
    b_st = _norm(tr_bas) * g_bas * pump_bas
    sy_st = _norm(tr_synth) * g_synth * pump_synth

    miks = (k_st + s_st + h_st + p_st + b_st + sy_st) * g_miks
    miks = uveljavi_master_eq(miks, fs, eq_low, eq_high)
    m = np.max(np.abs(miks))
    if m > 0.98:
        miks = miks / m * 0.98

    stemi = [uveljavi_master_eq(s, fs, eq_low, eq_high) for s in (k_st, s_st, h_st, p_st, b_st, sy_st)]

    ts = int(time.time())
    imena = ["self_disco_kick", "self_disco_snare", "self_disco_hat",
             "self_disco_perc", "self_eurodisco_bas", "self_eurodisco_synth"]
    poti = [os.path.join(MAPA_PROJEKTA, f"{n}_{ts}.wav") for n in imena]
    pot_miks = os.path.join(MAPA_PROJEKTA, f"self_eurodisco_polni_miks_{ts}.wav")

    for pot, s in zip(poti, stemi):
        _zapisi(pot, s, bool(normiraj_stemse))
    wavfile.write(pot_miks, fs, np.int16(np.clip(miks, -1.0, 1.0) * 32767))

    try:
        with open(POT_MATRICE_TXT, "w", encoding="utf-8") as f:
            f.write("\n".join(os.path.abspath(p) for p in poti))
        shutil.copy2(pot_miks, POT_MATRICE_WAV)
    except Exception as e:
        print(f"🚨 [MATRICA] {e}")

    ton = ""
    if opis["lestvica"]:
        ton = f" | {opis['ime_tona']} {'dur' if opis['lestvica'] == 'major' else 'mol'}"
    slog = f"{slog_def['ime']} - {bpm:g} BPM{ton} - Master EQ Active (AI Seed: {seed})"
    status = (f"✅ Zmešano! Mouse Chord (desni + levi klik) v Ableton uvozi vseh 6 stezic.\n"
              f"⏱️ V Abletonu nastavi {bpm:g} BPM: {takti} taktov = {skupno / fs:.3f} s | "
              f"CFG {1 + 9 * c:.1f} | Kick Punch {punch:.0f}% | Variation {var * 100:.0f}%")
    if opis["kick"]:
        status += f"\n📝 Prompt določa {opis['kick']} kick."
    if opis["bpm"] is not None:
        status += "\n📝 BPM iz prompta ima prednost pred drsnikom."
    if opis["opozorila"]:
        status += "\n⚠️ " + "; ".join(opis["opozorila"])
    return (*poti, pot_miks, slog, status, *poti, pot_miks)


# ---------------------------------------------------------------------------
# Gradio
# ---------------------------------------------------------------------------
CSS = "body, .gradio-container { background-color: #0b0c10 !important; color: #c5c6c7 !important; }"


def zgradi_ui():
    with gr.Blocks(title="AI Eurodisco Mixer & EQ") as ui:
        gr.Markdown("<h1 style='text-align:center;color:#ff007f;'>🎛 AI EURODISCO MIXER & EQ</h1>")

        with gr.Row():
            hw = [gr.Textbox(label=l, value=v) for l, v in (
                ("💻 CPU", "0%"), ("🌡️ Temp", "N/A"), ("⚡ GPU", "N/A"),
                ("🔥 GPU Temp", "N/A"), ("💾 VRAM", "N/A"), ("🧠 RAM", "0/0 GB"))]
            btn_hw = gr.Button("🔄")
        btn_hw.click(fn=pridobi_strojno, outputs=hw)
        gr.Timer(value=3).tick(fn=pridobi_strojno, outputs=hw)

        gr.Markdown("⚡ *Mouse Chord (Desni + Levi klik) v Ableton uvozi **vseh 6 ločenih stems** naenkrat!*")

        with gr.Row():
            with gr.Column():
                slog = gr.Textbox(label="🎲 TRENUTNO IZBRAN SLOG ARANŽMAJA", value="Klikni gumb...", interactive=False)
                prompt = gr.Textbox(label="Opombe (Prompt)", value="Authentic Melodic Eurodisco",
                                    info="Npr.: Modern Talking, Afro House, soft/warm kick, punchy kick, "
                                         "C dur, A minor, 128 bpm")
                dolzina = gr.Slider(4.0, 16.0, step=4.0, value=8.0,
                                    label="Dolžina zanke (približno sekund, zaokroženo na sodo število taktov)")
                seed = gr.Number(value=777, label="🔮 GLAVNI AI SEED")

                gr.Markdown("### 🧠 GENERATOR")
                bpm = gr.Slider(100, 145, step=1, value=120, label="⏱️ TEMPO (BPM)")
                cfg = gr.Slider(1.0, 10.0, step=0.5, value=1.0,
                                label="🧲 GUIDANCE SCALE / CFG (pumping, harmoniki, bell)")
                punch = gr.Slider(0, 100, step=5, value=50,
                                  label="👊 KICK PUNCH / WARMTH (0 = topel, 100 = klubski)")
                variacija = gr.Slider(0, 100, step=5, value=0,
                                      label="🌡️ MELODIC VARIATION / TEMPERATURE (%)")

                gr.Markdown("### 🎚️ KANALNI REGULATORJI GLASNOSTI")
                v_kick = gr.Slider(0, 100, step=5, value=95, label="🥁 1. KICK VOL (%)")
                v_snare = gr.Slider(0, 100, step=5, value=70, label="💥 2. SNARE VOL (%)")
                v_hat = gr.Slider(0, 100, step=5, value=65, label="🎩 3. HI-HATS VOL (%)")
                v_perc = gr.Slider(0, 100, step=5, value=60, label="🔔 4. COWBELL VOL (%)")
                v_bas = gr.Slider(0, 100, step=5, value=85, label="🎸 5. SYNTH BASS VOL (%)")
                v_synth = gr.Slider(0, 100, step=5, value=75, label="🎹 6. SYNTH LEAD VOL (%)")

                gr.Markdown("### 🎛 MASTER STRIP (VOLUME + EQ)")
                v_master = gr.Slider(0, 100, step=5, value=90, label="🚀 SKUPNA MASTER GLASNOST MIKSA (%)")
                eq_low = gr.Slider(-12, 12, step=1, value=3, label="🎚️ MASTER BASS EQ (pod 300 Hz) dB")
                eq_high = gr.Slider(-12, 12, step=1, value=4, label="🎚️ MASTER TREBLE EQ (nad 4000 Hz) dB")
                norm = gr.Checkbox(value=True, label="Stemse normaliziraj na polno jakost "
                                                      "(izklopljeno: faderji vplivajo tudi na izvožene stezice)")
                btn = gr.Button("🔥 ZMEŠAJ IN UVELJAVI MASTER EQ", variant="primary")

            with gr.Column():
                gr.Markdown("### 📥 STUDIO STEZE (WAV)")
                oznake = ["1. KICK", "2. SNARE & CLAP", "3. HI-HATS", "4. COWBELL",
                          "5. SYNTH BASS", "6. SYNTH LEAD", "7. POLNI MIKS"]
                audio, files = [], []
                for o in oznake:
                    audio.append(gr.Audio(label=f"{o} (WAV)", type="filepath"))
                    files.append(gr.File(label=f"Prenesi {o}", type="filepath"))
                status = gr.Textbox(label="STATUS", value="Čakam na generiranje...", lines=4,
                                    interactive=False)

        btn.click(
            fn=generiraj_eurodisco_podlago,
            inputs=[prompt, dolzina, v_kick, v_snare, v_hat, v_perc, v_bas, v_synth,
                    v_master, eq_low, eq_high, seed, norm, cfg, punch, variacija, bpm],
            outputs=[*audio, slog, status, *files],
        )
    return ui


if __name__ == "__main__":
    threading.Thread(target=mouse_chord_zanka, daemon=True).start()
    threading.Thread(target=monitor_zanka, daemon=True).start()
    ui = zgradi_ui()
    kw = dict(server_name="127.0.0.1", server_port=7860, inbrowser=True, share=False,
              show_error=True, allowed_paths=[MAPA_PROJEKTA, MAPA_MATRICE])
    try:
        ui.launch(css=CSS, **kw)          # Gradio 6
    except TypeError:
        ui.launch(**kw)                   # starejši Gradio (brez css v launch)
