#!/usr/bin/env python3
"""OwnLobby Live Draw audio generator.

Every sound is composed and synthesised by this script (numpy only for DSP,
soundfile/libsndfile for MP3 encoding). No samples, no third-party material.

    python render_draw_audio.py --out <dir> [--only championship,open,...]

Writes 3 BGM loops + 6 SFX (MP3, 44.1 kHz stereo, CBR ~128 kbps), a tiny WAV
fallback for the tick, manifest.json and LICENSE-AUDIO.md into <dir>.
Deterministic: fixed seed, no wall-clock input.
"""
import argparse
import hashlib
import json
import os
import sys
import zlib

import numpy as np
import soundfile as sf

SR = 44100
SEED = 20260101
MP3_LEVEL = 0.66          # libsndfile compression level -> ~128 kbps CBR
GENERATOR = "scripts/audio/render_draw_audio.py"


def rng_for(name):
    return np.random.default_rng(SEED + zlib.crc32(name.encode()))


# ----------------------------------------------------------------- basics
def mtof(m):
    return 440.0 * 2.0 ** ((np.asarray(m, dtype=float) - 69.0) / 12.0)


def db(x):
    return 10 ** (x / 20.0)


def sec(t):
    return int(round(t * SR))


def silence(n):
    return np.zeros((n, 2))


def place(buf, start, sig, gain=1.0, wrap=True):
    """Add sig (m,2)|(m,1) into buf at sample `start`; wraps circularly for loops."""
    n, m = len(buf), len(sig)
    start = int(start)
    if wrap:
        start %= n
        first = min(m, n - start)
        buf[start:start + first] += sig[:first] * gain
        pos, rem = first, m - first
        while rem > 0:
            k = min(rem, n)
            buf[:k] += sig[pos:pos + k] * gain
            pos += k
            rem -= k
    else:
        if start >= n:
            return
        end = min(n, start + m)
        buf[start:end] += sig[:end - start] * gain


def stereo(x, pan=0.0):
    """mono -> stereo equal-power pan (-1..1)."""
    th = (pan + 1.0) * np.pi / 4.0
    return np.stack([x * np.cos(th), x * np.sin(th)], axis=1)


def noise(n, rng):
    return rng.standard_normal(n)


# ---------------------------------------------------------------- filters
def _nextfast(n):
    best = 1 << (n - 1).bit_length()
    p5 = 1
    while p5 < best:
        p35 = p5
        while p35 < best:
            p = p35
            while p < n:
                p *= 2
            best = min(best, p)
            p35 *= 3
        p5 *= 5
    return best


def _filt(x, magfn, circular=False):
    n = x.shape[0]
    if circular and n >= 8192:
        pad = 4096
        xp = np.concatenate([x[-pad:], x, x[:pad]], axis=0)
        nfft = _nextfast(len(xp))
        X = np.fft.rfft(xp, n=nfft, axis=0)
        M = magfn(np.fft.rfftfreq(nfft, 1.0 / SR))
        if x.ndim == 2:
            M = M[:, None]
        return np.fft.irfft(X * M, n=nfft, axis=0)[pad:pad + n]
    nfft = _nextfast(n)
    X = np.fft.rfft(x, n=nfft, axis=0)
    M = magfn(np.fft.rfftfreq(nfft, 1.0 / SR))
    if x.ndim == 2:
        M = M[:, None]
    return np.fft.irfft(X * M, n=nfft, axis=0)[:n]


def lp(x, fc, order=2):
    return _filt(x, lambda f: 1.0 / np.sqrt(1.0 + (f / fc) ** (2 * order)), circular=(x.shape[0] >= SR * 10))


def hp(x, fc, order=2):
    return _filt(x, lambda f: 1.0 / np.sqrt(1.0 + (fc / np.maximum(f, 1e-6)) ** (2 * order)), circular=(x.shape[0] >= SR * 10))


def bp(x, lo, hi, order=2):
    return hp(lp(x, hi, order), lo, order)


def sweep_lp(x, fc_env, order=2, nbank=12):
    """Time-varying low-pass: crossfade between a bank of fixed zero-phase LPs."""
    fc = np.clip(fc_env, 60.0, 19000.0)
    edges = np.geomspace(max(fc.min() * 0.97, 50.0), fc.max() * 1.03 + 1.0, nbank)
    pos = np.interp(np.log(fc), np.log(edges), np.arange(nbank))
    shp = (-1,) + (1,) * (x.ndim - 1)
    out = np.zeros_like(x)
    for k in range(nbank):
        w = np.clip(1.0 - np.abs(pos - k), 0.0, 1.0)
        if not w.any():
            continue
        out += lp(x, edges[k], order) * w.reshape(shp)
    return out


def smooth_env(n, points, wrap=False):
    """Piecewise-linear control curve through [(t_sec, value), ...], smoothed."""
    t = np.array([p[0] for p in points]) * SR
    v = np.array([p[1] for p in points], dtype=float)
    e = np.interp(np.arange(n), t, v)
    k = 441
    return np.convolve(np.pad(e, k, mode="edge"), np.hanning(2 * k + 1) / np.hanning(2 * k + 1).sum(), "same")[k:-k]


# ----------------------------------------------------------- oscillators
def saw(freq, n, phase0=0.0):
    f = np.broadcast_to(np.asarray(freq, dtype=float), (n,))
    dt = f / SR
    ph = (phase0 + np.cumsum(dt) - dt) % 1.0
    y = 2.0 * ph - 1.0
    m = ph < dt
    x = ph[m] / dt[m]
    y[m] -= 2 * x - x * x - 1
    m = ph > 1.0 - dt
    x = (ph[m] - 1.0) / dt[m]
    y[m] -= x * x + 2 * x + 1
    return y


def sine(freq, n, phase0=0.0):
    f = np.broadcast_to(np.asarray(freq, dtype=float), (n,))
    return np.sin(2 * np.pi * (phase0 + np.cumsum(f) / SR))


def adsr(n, a, d, s, r, curve=3.0):
    t = np.arange(n) / SR
    T = n / SR
    x = np.clip(t / max(a, 1e-4), 0, 1)
    att = x * x * (3 - 2 * x)
    dec = s + (1 - s) * np.exp(-np.maximum(t - a, 0) / max(d, 1e-4) * curve)
    env = np.where(t < a, att, dec)
    rel = np.clip((T - t) / max(r, 1e-4), 0, 1)
    return env * np.where(t > T - r, rel * rel * (3 - 2 * rel), 1.0)


def supersaw(freq, dur, rng, voices=7, detune=14.0, spread=0.8, vib=0.0):
    n = sec(dur)
    t = np.arange(n) / SR
    out = np.zeros((n, 2))
    offs = np.linspace(-1, 1, voices) if voices > 1 else np.zeros(1)
    for o in offs:
        cents = o * detune + rng.uniform(-1, 1) * detune * 0.12
        f = freq * 2.0 ** (cents / 1200.0)
        if vib:
            f = f * (1 + vib * np.sin(2 * np.pi * (5.0 + rng.uniform(-.4, .4)) * t + rng.uniform(0, 6.28)))
        y = saw(f, n, rng.random())
        out += stereo(y, o * spread * (1 if rng.random() > .3 else -1))
    return out / np.sqrt(voices)


def chorus(x, rng, rate=0.35, depth_ms=5.0, base_ms=16.0, voices=3, mix=0.5):
    n = len(x)
    idx = np.arange(n)
    wet = np.zeros_like(x)
    for v in range(voices):
        for ch in range(2):
            ph = rng.uniform(0, 6.28)
            lfo = np.sin(2 * np.pi * rate * (1 + .13 * v) * idx / SR + ph + ch * 1.7)
            pos = (idx - (base_ms + 3 * v + depth_ms * lfo) * SR / 1000.0) % n
            i0 = pos.astype(int)
            fr = pos - i0
            wet[:, ch] += x[i0, ch] * (1 - fr) + x[(i0 + 1) % n, ch] * fr
    return x * (1 - mix) + wet / voices * mix


def echo(x, delay, fb=0.4, taps=4, wrap=True, lpf=4500):
    out = np.zeros_like(x)
    cur = x
    d = sec(delay)
    for k in range(taps):
        cur = np.roll(cur, d, axis=0)
        if not wrap:
            cur[:d * (k + 1)] = 0
        cur = lp(cur[:, ::-1] * fb, lpf, 1) if k >= 0 else cur   # ping-pong + darken
        out += cur
    return out


def softclip(x, drive=1.5):
    return np.tanh(x * drive) / np.tanh(drive)


# ----------------------------------------------------------------- reverb


def make_ir(rt60, rng, damp=6000.0, predelay=0.015, lowcut=140.0):
    n = sec(rt60 * 1.25)
    t = np.arange(n) / SR
    ir = rng.standard_normal((n, 2)) * (10 ** (-3.0 * t / rt60))[:, None]
    ir *= np.clip(t / 0.012, 0, 1)[:, None]                       # soft onset
    dark = lp(ir, damp, 2)
    mixv = np.clip(t / (rt60 * 0.5), 0, 1)[:, None]               # highs die earlier
    ir = ir * (1 - mixv) + lp(dark, damp * 0.5, 2) * mixv
    ir = hp(ir, lowcut, 1)
    ir = np.concatenate([np.zeros((sec(predelay), 2)), ir])
    return ir / np.sqrt((ir ** 2).sum() / 2.0)


def reverb(x, ir, wrap=True):
    n, m = len(x), len(ir)
    N = n + m - 1
    L = _nextfast(N)
    y = np.fft.irfft(np.fft.rfft(x, L, axis=0) * np.fft.rfft(ir, L, axis=0), L, axis=0)[:N]
    out = y[:n].copy()
    if wrap:
        tail, k = y[n:], 0
        while k < len(tail):
            seg = tail[k:k + n]
            out[:len(seg)] += seg
            k += n
    return out


# ---------------------------------------------------------------- drums
def kick(rng, f0=47.0, f1=190.0, dur=0.45, decay=0.17, click=0.25, drive=2.2):
    n = sec(dur)
    t = np.arange(n) / SR
    f = f0 + (f1 - f0) * np.exp(-t / 0.032)
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / decay)
    body *= 1 - np.exp(-t / 0.0008)
    c = np.diff(noise(n + 1, rng)) * np.exp(-t / 0.0035) * click
    return stereo(softclip(body + c, drive) * .9)


def snare(rng, body=185.0, dur=0.3, snap=1.0, tone=0.55):
    n = sec(dur)
    t = np.arange(n) / SR
    nz = bp(np.pad(noise(n, rng), (0, 2048)), 1400, 9500, 2)[:n] * np.exp(-t / 0.085) * snap
    tn = np.sin(2 * np.pi * np.cumsum(body * (1 + .5 * np.exp(-t / .02))) / SR) * np.exp(-t / 0.06) * tone
    return stereo(softclip(nz * 1.4 + tn, 1.4) * .75)


def clap(rng, dur=0.32):
    n = sec(dur)
    t = np.arange(n) / SR
    base = bp(np.pad(noise(n, rng), (0, 2048)), 800, 4200, 2)[:n]
    env = np.zeros(n)
    for k, off in enumerate((0.0, 0.010, 0.021, 0.034)):
        s = sec(off)
        env[s:] += np.exp(-(t[:n - s]) / (0.006 if k < 3 else 0.09)) * (0.8 if k < 3 else 1.0)
    return stereo(softclip(base * env * 1.8, 1.4) * .8)


def hat(rng, dur=0.06, bright=7500.0):
    n = sec(dur)
    t = np.arange(n) / SR
    x = hp(np.pad(noise(n, rng), (0, 1024)), bright, 2)[:n] * np.exp(-t / (dur / 4.0))
    return stereo(x * 0.7)


def timpani(f, rng, dur=1.9, hard=1.0):
    n = sec(dur)
    t = np.arange(n) / SR
    out = np.zeros(n)
    for r, a, d in ((1.0, 1.0, 0.95), (1.5, .5, .55), (1.99, .38, .4), (2.44, .2, .3), (2.91, .1, .22)):
        fr = f * r * (1 + .12 * np.exp(-t / .07))
        out += a * np.sin(2 * np.pi * np.cumsum(fr) / SR + rng.uniform(0, 6)) * np.exp(-t / d)
    thump = lp(np.pad(noise(n, rng), (0, 2048)), 450, 2)[:n] * np.exp(-t / 0.02) * 2.0 * hard
    out = (out * (1 - np.exp(-t / 0.002)) + thump)
    return stereo(softclip(out * .55, 1.6) * .8)


def taiko(f, rng, dur=1.1):
    n = sec(dur)
    t = np.arange(n) / SR
    fr = f * (1 + .55 * np.exp(-t / .05))
    body = np.sin(2 * np.pi * np.cumsum(fr) / SR) * np.exp(-t / .22)
    skin = bp(np.pad(noise(n, rng), (0, 2048)), 120, 1800, 2)[:n] * np.exp(-t / 0.05) * 1.2
    return stereo(softclip(body * 1.1 + skin, 1.8) * .85)


def cymbal(rng, dur=2.4, bright=3800.0, atk=0.0):
    n = sec(dur)
    t = np.arange(n) / SR
    x = hp(np.pad(noise(n, rng), (0, 4096)), bright, 2)[:n]
    env = np.exp(-t / (dur / 4.5))
    if atk:
        env = env * np.clip(t / atk, 0, 1) ** 2
    return np.stack([x * env, hp(np.pad(noise(n, rng), (0, 4096)), bright, 2)[:n] * env], axis=1) * 0.6


def impact(rng, dur=2.2, f0=95.0, f1=34.0, boom=1.0):
    n = sec(dur)
    t = np.arange(n) / SR
    f = f1 + (f0 - f1) * np.exp(-t / 0.12)
    sub = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / (dur / 3.2)) * (1 - np.exp(-t / .003))
    nz = lp(np.pad(noise(n, rng), (0, 2048)), 2500, 2)[:n]
    nz = nz[:, None] * np.exp(-t / .55)[:, None] * np.array([1, 1])
    nz = lp(nz, 900, 1)[:n] * 1.4 + np.diff(noise(n + 1, rng))[:, None] * np.exp(-t / .03)[:, None] * 0.5
    return softclip(stereo(sub * 1.1) + nz * 0.6, 1.5) * boom


def riser(n, rng, f_lo=300.0, f_hi=12000.0, curve=2.0, tone=None, amp_curve=2.2):
    """noise riser (lowpass opening) with optional rising saw pitch (f0,f1)."""
    u = np.linspace(0, 1, n)
    x = np.stack([noise(n, rng), noise(n, rng)], axis=1)
    x = hp(sweep_lp(x, f_lo * (f_hi / f_lo) ** (u ** curve), 2, 10), 200, 1)
    x = x * (u ** amp_curve)[:, None]
    if tone:
        f = tone[0] * (tone[1] / tone[0]) ** (u ** 1.6)
        for d in (-9, 0, 9):
            x += stereo(saw(f * 2 ** (d / 1200), n, rng.random()) * 0.12, d / 14.0) * (u ** (amp_curve + .5))[:, None]
    return x


def sidechain(n, times, depth=0.8, tau=0.11, length=0.45):
    g = np.ones(n)
    m = sec(length)
    c = 1 - depth * np.exp(-np.arange(m) / SR / tau)
    c[:sec(0.004)] = np.minimum(c[:sec(0.004)], 1) * np.linspace(1, c[sec(0.004)], sec(0.004))
    for t0 in times:
        s = sec(t0) % n
        k = min(m, n - s)
        g[s:s + k] = np.minimum(g[s:s + k], c[:k])
        if k < m:
            g[:m - k] = np.minimum(g[:m - k], c[k:])
    return g


# ------------------------------------------------------------ mastering
def lufs(x):
    """Approximate integrated loudness (BS.1770-style K-weighting, gated)."""
    n = len(x)
    nfft = _nextfast(n)
    f = np.fft.rfftfreq(nfft, 1.0 / SR)
    hs = 1.0 + (10 ** (4.0 / 20) - 1.0) / (1.0 + (1500.0 / np.maximum(f, 1)) ** 4)
    hpm = 1.0 / np.sqrt(1.0 + (38.0 / np.maximum(f, 1e-3)) ** 4)
    y = np.fft.irfft(np.fft.rfft(x, n=nfft, axis=0) * (hs * hpm)[:, None], n=nfft, axis=0)[:n]
    blk, hop = sec(0.4), sec(0.1)
    if len(y) < blk:
        return -0.691 + 10 * np.log10(max((y ** 2).mean(0).sum(), 1e-12))
    p = (y ** 2).sum(1)
    c = np.concatenate([[0], np.cumsum(p)])
    ms = (c[blk::hop][:len(range(0, len(y) - blk + 1, hop))] - c[0:len(y) - blk + 1:hop]) / blk
    L = -0.691 + 10 * np.log10(np.maximum(ms, 1e-12))
    ms1 = ms[L > -70]
    if not len(ms1):
        return -70.0
    rel = -0.691 + 10 * np.log10(ms1.mean()) - 10
    ms2 = ms[L > rel]
    return -0.691 + 10 * np.log10(ms2.mean())


def _smin(g, W):
    out, span = g.copy(), 1
    while span * 2 <= W:
        out = np.minimum(out, np.roll(out, -span))
        span *= 2
    out = np.minimum(out, np.roll(out, -(W - span)))
    return np.roll(out, W // 2)


def limiter(x, ceil_db, look_ms=6.0):
    ceil = db(ceil_db)
    g = np.minimum(1.0, ceil / np.maximum(np.abs(x).max(1), 1e-9))
    w = max(3, sec(look_ms / 1000.0))
    gm = _smin(g, w * 2 + 1)
    nfft = _nextfast(len(g))
    k = np.zeros(nfft)
    ker = np.hanning(w + 2)[1:-1]
    k[:len(ker)] = ker / ker.sum()
    k = np.roll(k, -len(ker) // 2)
    gs = np.fft.irfft(np.fft.rfft(gm, n=nfft) * np.fft.rfft(k, n=nfft), n=nfft)[:len(g)]
    y = x * np.minimum(gs, 1.0)[:, None]
    return np.clip(y, -ceil, ceil)


def master(x, target=-16.0, ceil_db=-1.8, lowcut=28.0):
    x = hp(x, lowcut, 2)
    for _ in range(3):
        x = x * db(target - lufs(x))
        x = limiter(x, ceil_db)
    return x


def fade(x, fin=0.0, fout=0.0):
    x = x.copy()
    if fin:
        x[:sec(fin)] *= np.linspace(0, 1, sec(fin))[:, None] ** 2
    if fout:
        x[-sec(fout):] *= np.linspace(1, 0, sec(fout))[:, None] ** 2
    return x


# ------------------------------------------------------- harmony helpers
CH = {  # name -> (pitch class, third)
    "Dm": (2, 3), "Bb": (10, 4), "F": (5, 4), "C": (0, 4), "Gm": (7, 3), "A": (9, 4),
    "Am": (9, 3), "G": (7, 4),
}


def chord_root(name, lo=43):
    pc = CH[name][0]
    return lo + (pc - lo) % 12


# ============================================================ BGM 1
def bgm_championship():
    rng = rng_for("championship")
    bpm, bars = 92, 24
    beat = 60.0 / bpm
    bar = 4 * beat
    L = sec(bars * bar)
    prog = (["Dm", "Bb", "F", "C", "Dm", "Bb", "Gm", "A"] * 2 +
            ["F", "C", "Dm", "Bb", "F", "C", "Bb", "A"])
    sec_level = [0.62, 0.85, 1.0]             # strings per 8-bar section
    strings = silence(L)
    ost = silence(L)
    brass = silence(L)
    lead = silence(L)
    bass = silence(L)
    perc = silence(L)
    fx = silence(L)
    kt = {}

    def cache(key, fn):
        if key not in kt:
            kt[key] = fn()
        return kt[key]

    for b, name in enumerate(prog):
        s = b // 8
        t0 = b * bar
        r = chord_root(name, 43)
        third = CH[name][1]
        # --- strings: long layered voicings
        voicing = [r, r + 7, r + 12, r + 12 + third, r + 19, r + 24]
        for i, m in enumerate(voicing):
            d = bar + 0.9
            y = supersaw(mtof(m), d, rng, voices=5, detune=13, spread=0.9, vib=0.0025)
            y *= adsr(len(y), 0.7 if i < 3 else 0.9, 0.5, 0.9, 0.9)[:, None]
            place(strings, sec(t0 - 0.12), y, sec_level[s] * (0.55 if i < 2 else 0.4))
        # --- contrabass
        y = supersaw(mtof(r - 12), bar + 0.15, rng, voices=2, detune=5, spread=.2)
        y = lp(y, 380, 2) * adsr(len(y), 0.04, 0.3, 0.9, 0.2)[:, None]
        y += stereo(sine(mtof(r - 12), len(y)) * adsr(len(y), .03, .3, .9, .2)) * .6
        place(bass, sec(t0), y, 0.55 * (0.7 if s in (0, 3) else 1.0))
        # --- rising ostinato (8ths)
        tones = [r + 12, r + 19, r + 24, r + 24 + third, r + 31, r + 36]
        pat = [0, 1, 2, 3, 2, 3, 4, 5] if s != 3 else [0, 1, 2, 1, 0, 1, 2, 3]
        lvl = (0.22, 0.36, 0.42, 0.26)[s] + (0.1 * (b % 8) / 8.0 if s == 0 else 0)
        for k, pi in enumerate(pat):
            m = tones[pi]
            y = supersaw(mtof(m), 0.3, rng, voices=3, detune=9, spread=.7)
            y *= adsr(len(y), 0.008, 0.09, 0.15, 0.08)[:, None]
            place(ost, sec(t0 + k * beat / 2), y, lvl * (1.0 if k % 2 == 0 else 0.72))
        # --- brass swells (B, C sections; whisper in A's last 2 bars and D)
        if s in (1, 2) or (s == 0 and b % 8 >= 6) or s == 3:
            lv = {0: 0.35, 1: 0.7, 2: 0.95, 3: 0.4}[s]
            for i, m in enumerate([r, r + 7, r + 12, r + 12 + third]):
                y = supersaw(mtof(m), bar + 0.5, rng, voices=3, detune=7, spread=.5, vib=.002)
                y *= adsr(len(y), 1.2, 0.5, 0.85, 0.5)[:, None]
                place(brass, sec(t0), y, lv * 0.45)
        # --- timpani / taiko
        tf = mtof(38 + (CH[name][0] - 2) % 12)
        tim = cache(("t", round(float(tf), 1)), lambda: timpani(tf, rng))
        place(perc, sec(t0), tim, (0.55, 0.75, 0.95)[s])
        if s in (1, 2):
            place(perc, sec(t0 + 2 * beat), tim, 0.35)
            tk = cache(("k", 1), lambda: taiko(mtof(41), rng))
            place(perc, sec(t0), tk, 0.7 if s == 1 else 0.95)
            place(perc, sec(t0 + 2.5 * beat), tk, 0.5 if s == 1 else 0.7)
            place(perc, sec(t0 + 3.5 * beat), tk, 0.35 if s == 1 else 0.55)
        if b % 8 == 7:   # timpani roll + snare roll + riser into next section
            for j in range(12):
                place(perc, sec(t0 + 2 * beat + j * beat / 6), tim, 0.15 + 0.5 * j / 11)
            sn = cache("sn", lambda: snare(rng, 200, .2, .8, .3))
            for j in range(16):
                place(perc, sec(t0 + 2 * beat + j * beat / 8), sn, 0.08 + 0.45 * (j / 15) ** 1.5)
            place(fx, sec(t0), riser(sec(bar), rng, 400, 14000, tone=(300, 1800)), 0.55)
        if b % 8 == 0:
            place(fx, sec(t0), cache("cym", lambda: cymbal(rng, 3.2, 3500)), (0.6, 0.75, 0.95)[s])
            place(fx, sec(t0), cache("imp", lambda: impact(rng, 2.4, 80, 36, 0.8)), 0.6 if s else 0.4)
    # --- melody (section C), doubled at the octave in the 2nd half
    mel = [
        [(0, 69, 1.5), (1.5, 72, .5), (2, 77, 2)], [(0, 76, 1.5), (1.5, 74, .5), (2, 72, 2)],
        [(0, 74, 1.5), (1.5, 77, .5), (2, 81, 2)], [(0, 79, 1.5), (1.5, 77, .5), (2, 74, 2)],
        [(0, 77, 1), (1, 81, 1), (2, 84, 2)], [(0, 79, 1), (1, 84, 1), (2, 88, 2)],
        [(0, 86, 1.5), (1.5, 84, .5), (2, 82, 1), (3, 81, 1)], [(0, 88, 1.5), (1.5, 86, .5), (2, 85, 2)],
    ]
    for i, notes in enumerate(mel):
        t0 = (16 + i) * bar
        for (bt, m, dd) in notes:
            d = dd * beat + 0.35
            y = supersaw(mtof(m), d, rng, voices=5, detune=10, spread=.6, vib=.004)
            y *= adsr(len(y), 0.07, 0.3, 0.8, 0.3)[:, None]
            place(lead, sec(t0 + bt * beat), y, 0.5)
            if i >= 4:
                y2 = supersaw(mtof(m - 12), d, rng, voices=3, detune=8, spread=.4)
                y2 *= adsr(len(y2), 0.1, 0.3, 0.8, 0.3)[:, None]
                place(lead, sec(t0 + bt * beat), y2, 0.35)
    # --- bus processing
    strings = chorus(lp(strings, 4800, 2), rng, 0.32, 5.5, 17, 3, 0.55)
    ost = lp(ost, 6500, 1)
    bar_phase = (np.arange(L) / SR % bar) / bar
    sw = 520 + 3200 * np.clip(bar_phase / 0.8, 0, 1) ** 1.4
    brass = softclip(sweep_lp(brass, sw, 2), 1.4)
    lead = lp(lead, 7500, 1)
    ir = make_ir(2.9, rng, damp=5200)
    wet = reverb(strings * .7 + brass * .55 + lead * .5 + ost * .35 + perc * .25 + fx * .45, ir)
    mix = strings + ost * .9 + brass + lead + bass + perc * .95 + fx + wet * 0.85
    return master(mix, -16.0, -1.8)


# ============================================================ BGM 2
def bgm_arena():
    rng = rng_for("arena")
    bpm, bars = 124, 32
    beat = 60.0 / bpm
    bar = 4 * beat
    st = beat / 4
    L = sec(bars * bar)
    chords = ["Am", "F", "C", "G"]
    kicks, kick_buf = [], silence(L)
    drums, bass_b, stab, pad, arp, lead, crowd_fx, fx = (silence(L) for _ in range(8))
    k_s = kick(rng)
    cl, sn = clap(rng), snare(rng, 200, 0.25, 1.0, .35)
    hc, ho = hat(rng, .045), hat(rng, .28, 6500)
    imp, cym = impact(rng, 2.6, 110, 38, .9), cymbal(rng, 3.0, 4500)
    for b in range(bars):
        S = b // 8
        bi = b % 8
        name = chords[b % 4]
        r = chord_root(name, 45)
        third = CH[name][1]
        t0 = b * bar
        kick_on = S in (1, 3) or (S == 0 and b >= 4)
        last_drop = bi == 7
        if kick_on:
            for beat_i in range(4):
                if last_drop and beat_i == 3 and S != 0:
                    continue
                kicks.append(t0 + beat_i * beat)
                place(kick_buf, sec(t0 + beat_i * beat), k_s, 0.95)
        # pads (supersaw chord, sustained)
        padlvl = (0.35 + .04 * b, 0.28, 0.85, 0.45)[S]
        for m in (r, r + 7, r + 12 + third, r + 19, r + 24):
            y = supersaw(mtof(m + 12 * (m < 48)), bar + 0.1, rng, voices=7, detune=22, spread=.95)
            y *= adsr(len(y), 0.08, 0.2, 1.0, 0.12)[:, None]
            place(pad, sec(t0), y, padlvl * 0.35)
        # bass (offbeat 16ths) + sub
        if S in (1, 3):
            for stp, ln, oc in ((2, 2.5, 0), (6, 2.5, 0), (10, 2.5, 0), (11, 1.2, 12), (14, 1.5, 0), (15, 1, 12)):
                m = r - 12 + oc
                n = sec(ln * st)
                y = (saw(mtof(m), n, 0) + saw(mtof(m) * 1.003, n, .3)) * .5
                y = lp(y[:, None] * np.array([1, 1]), 700 if not oc else 1100, 2)
                y += stereo(sine(mtof(m), n)) * .9
                y *= adsr(n, 0.004, 0.2, 0.9, 0.03)[:, None]
                place(bass_b, sec(t0 + stp * st), y, 0.6)
        # stabs
        if S in (1, 3):
            for stp in ((3, 6, 10, 14) if S == 1 else (2, 3, 6, 10, 11, 14)):
                for m in (r + 12, r + 12 + third, r + 19):
                    y = supersaw(mtof(m), 0.2, rng, voices=7, detune=24, spread=.95)
                    y *= adsr(len(y), 0.003, 0.07, 0.2, 0.07)[:, None]
                    place(stab, sec(t0 + stp * st), y, 0.3)
        # 16th pluck arp (final peak drop)
        if S == 3:
            tones = [r + 24, r + 24 + third, r + 31, r + 36]
            for stp in range(16):
                y = supersaw(mtof(tones[stp % 4] + (12 if stp % 8 == 7 else 0)), 0.14, rng, voices=3, detune=12, spread=.8)
                y *= adsr(len(y), 0.002, 0.05, 0.1, 0.05)[:, None]
                place(arp, sec(t0 + stp * st), y, 0.16 if stp % 2 else 0.22)
        # lead hook
        # drums: clap/snare, hats
        if S in (1, 3) or (S == 0 and bi == 7) or (S == 2 and b >= 20):
            for stp in (4, 12):
                if S == 2 and b < 22 and stp == 12:
                    continue
                place(drums, sec(t0 + stp * st), cl, 0.65)
                if S == 3:
                    place(drums, sec(t0 + stp * st), sn, 0.3)
        if S in (1, 3):
            for stp in range(16):
                if stp % 4 == 2:
                    place(drums, sec(t0 + stp * st), ho, 0.4)
                else:
                    place(drums, sec(t0 + stp * st), hc, 0.3 if stp % 2 else 0.42)
        elif S == 0 and b >= 2 or (S == 2 and b >= 20):
            for stp in range(0, 16, 2):
                place(drums, sec(t0 + stp * st), hc, 0.28 if stp % 4 else 0.38)
        # snare roll + riser on last bar of each 8, impact at section start
        if bi == 7:
            for j in range(16):
                place(drums, sec(t0 + j * st), sn, 0.08 + 0.5 * (j / 15) ** 1.6)
        if bi == 6:
            place(fx, sec(t0), riser(sec(2 * bar), rng, 300, 15000, tone=(220, 1760)), 0.6)
        if bi == 0:
            place(fx, sec(t0), imp, 0.75)
            place(fx, sec(t0), cym, 0.55)
    # lead melody (S in 2,3,4), anthemic 4-bar hook
    hook = [
        [(0, 81, 1), (1, 84, .5), (1.5, 83, .5), (2, 81, 1), (3, 76, 1)],
        [(0, 77, 1), (1, 81, .5), (1.5, 79, .5), (2, 77, 1), (3, 72, 1)],
        [(0, 79, 1), (1, 84, .5), (1.5, 86, .5), (2, 88, 1.5), (3.5, 86, .5)],
        [(0, 86, 1), (1, 83, 1), (2, 79, 1.5), (3.5, 81, .5)],
    ]
    for b in range(16, 32):
        S = b // 8
        lv = 0.5 if S == 2 else 0.7
        for (bt, m, dd) in hook[b % 4]:
            for o in ((0, 12) if S == 3 else (0,)):
                y = supersaw(mtof(m + o - (12 if S == 2 else 0)), dd * beat * 0.95 + 0.06, rng, voices=7, detune=16, spread=.7, vib=.003)
                y *= adsr(len(y), 0.01, 0.1, 0.8, 0.08)[:, None]
                place(lead, sec(b * bar + bt * beat), y, lv * (0.55 if o else 0.8))
    # crowd bed
    n = L
    cr = np.stack([noise(n, rng), noise(n, rng)], axis=1)
    cr = bp(cr, 500, 3200, 2)
    am = lp(noise(n, rng) * 40, 3.0, 1)
    am = 0.55 + 0.45 * am / (np.abs(am).max() + 1e-9)
    secenv = smooth_env(n, [(0, .5), (8 * bar, .55), (8 * bar + .01, .3), (16 * bar, .3), (16 * bar + .01, 1.0), (24 * bar - .01, 1.0),
                            (24 * bar, .45), (32 * bar, .5)])
    cr = cr * (am * secenv)[:, None]
    # --- bus processing
    sc_fast = sidechain(L, kicks, 0.82, 0.12)
    sc_pad = sidechain(L, kicks, 0.65, 0.2)
    pad = sweep_lp(pad, 900 + 6500 * smooth_env(L, [(0, .0), (8 * bar, 1), (8 * bar + .01, .15), (16 * bar, .6), (16 * bar + .01, 1.0), (24 * bar, 1.0),
                                                     (32 * bar, .0)]), 2) * sc_pad[:, None]
    bass_b = bass_b * sc_fast[:, None]
    ph = np.arange(L) / SR % (2 * bar) / (2 * bar)
    stab = sweep_lp(stab, 1400 + 5000 * (0.5 - 0.5 * np.cos(2 * np.pi * ph)), 2) * sc_fast[:, None]
    arp = arp * sc_fast[:, None]
    lead = lp(lead, 9000, 1)
    lead_d = lead + echo(lead, beat * 0.75, 0.35, 3, True, 5000) * 0.4
    mix_dry = kick_buf + drums + bass_b * 1.0 + stab * 0.9 + pad + arp + lead_d * 0.95 + fx * 0.9 + cr * 0.20
    ir = make_ir(1.8, rng, damp=7000)
    wet = reverb(stab * .4 + lead * .5 + pad * .3 + drums * .3 + fx * .35 + arp * .3, ir)
    mix = softclip(mix_dry + wet * 0.7, 1.15)
    return master(mix, -15.5, -1.8)


# ============================================================ BGM 3
def bgm_suspense():
    rng = rng_for("suspense")
    bpm, bars = 100, 24
    beat = 60.0 / bpm
    bar = 4 * beat
    e = beat / 2
    L = sec(bars * bar)
    drone, pad, arp, arp2, tick, perc, fx = (silence(L) for _ in range(7))
    kk = kick(rng, 42, 120, 0.7, 0.3, 0.12, 1.6)
    sn = snare(rng, 130, 0.5, 0.7, 0.8)
    tk = [tick_click(rng, 3000), tick_click(rng, 2000)]
    tom = taiko(mtof(36), rng, 1.3)
    root_pc = [0] * 8 + [0, 0, 1, 1, 0, 0, 1, 6] + [6, 6, 7, 7, 7, 8, 1, 1]
    for b in range(bars):
        S = b // 8
        t0 = b * bar
        pc = root_pc[b]
        r = 48 + (pc - 48) % 12
        # drone (per bar, overlapping)
        d_root = [0, 0, 6][S]
        dr = 24 + (d_root - 24) % 12
        y = stereo(sine(mtof(dr), sec(bar + .6))) * .9 + lp(supersaw(mtof(dr + 12), bar + .6, rng, voices=3, detune=8, spread=.5), 220, 2) * .7
        y *= adsr(len(y), 1.0, .5, 1.0, 1.0)[:, None]
        place(drone, sec(t0 - .3), y, 0.7 + 0.1 * S)
        # dissonant pad clusters
        if S >= 1 and b % 2 == 0:
            ints = [(0, 1, 7), (0, 6, 7), (0, 6, 10)][min(S - 1, 2)]
            for i, itv in enumerate(ints):
                y = supersaw(mtof(r + 12 + itv), 2 * bar + 0.5, rng, voices=3, detune=11, spread=.9, vib=.002)
                y *= adsr(len(y), 1.8, .5, 1.0, 1.4)[:, None]
                place(pad, sec(t0 - 0.3), y, 0.16 + 0.04 * S)
        # arpeggio 8ths
        pat = [0, 3, 7, 3, 0, 3, 7, 6] if b % 2 == 0 else [0, 3, 7, 10, 12, 10, 7, 6]
        for k in range(8):
            m = r + pat[k]
            n = sec(e * 1.4)
            y = (saw(mtof(m), n, 0) + saw(mtof(m) * 1.004, n, .5)) * .5
            y = stereo(y, -.4 if k % 2 else .4)
            y *= adsr(n, 0.002, 0.11, 0.12, 0.05)[:, None]
            place(arp, sec(t0 + k * e), y, (0.6 if k % 4 == 0 else 0.42))
        if S >= 2:
            for k in range(16):
                m = r + 24 + [0, 3, 7, 10][k % 4] + (6 if k % 8 == 7 else 0)
                n = sec(e * 0.7)
                y = stereo(saw(mtof(m), n, rng.random()) * adsr(n, 0.001, 0.05, 0.05, 0.03), -.6 if k % 2 else .6)
                place(arp2, sec(t0 + k * e / 2), y, 0.08 + 0.05 * (S - 2) + 0.05 * (b % 8) / 8)
        # tick-tock percussion
        dens = (1, 2, 4)[S]
        sub_n = 4 * dens
        for k in range(sub_n):
            tt = t0 + k * bar / sub_n
            alt = (k // dens) % 2
            lv = (0.6 if k % dens == 0 else 0.3)
            if S == 2 and b >= 20:
                lv *= 1 + 0.15 * (b - 19)
            place(tick, sec(tt), tk[alt] * np.array([[1.0 - .5 * alt, .5 + .5 * alt]]), lv)
        # kick / dark snare / toms
        place(perc, sec(t0), kk, 0.8 if S else 0.55)
        if S >= 1:
            place(perc, sec(t0 + 2 * beat), sn, 0.55)
            place(perc, sec(t0 + 2.5 * beat + (0 if b % 2 else 0)), kk, 0.3 if b % 2 else 0.0)
        if S >= 2 and b % 2 == 1:
            place(perc, sec(t0 + 3.5 * beat), kk, 0.5)
        if b % 8 == 7:
            for j in range(8):
                place(perc, sec(t0 + 2 * beat + j * beat / 4), tom, 0.12 + 0.35 * (j / 7))
        if b in (7,):
            place(fx, sec(t0 + 0.0), riser(sec(bar), rng, 300, 9000, tone=(110, 700)), 0.5)
        if b in (14, 22):
            place(fx, sec(t0), riser(sec(2 * bar), rng, 250, 10000, tone=(90, 880)), 0.6)
        if b in (0, 16):
            place(fx, sec(t0), impact(rng, 3.0, 70, 30, 0.8), 0.55)
    # filter sweeps (evolving), 12-bar sweeps with 2-bar wobble
    t = np.arange(L) / SR
    period = 12 * bar
    base = 400 * np.exp(np.log(9.0) * ((t % period) / period) ** 1.3)
    wob = 1 + 0.4 * np.sin(2 * np.pi * t / (2 * bar)) + 0.2 * np.sin(2 * np.pi * t / (bar / 2.0))
    arp = softclip(sweep_lp(arp, base * wob, 2), 1.5)
    arp2 = sweep_lp(arp2, base * 1.6 * wob, 2)
    pad = sweep_lp(pad, 500 + 900 * (0.5 - 0.5 * np.cos(2 * np.pi * t / (8 * bar))), 2)
    ir = make_ir(4.6, rng, damp=2600, lowcut=100)
    wet = reverb(arp * .6 + pad * .5 + perc * .5 + fx * .5 + arp2 * .5 + tick * .3, ir)
    mix = drone + pad + arp + arp2 + tick + perc + fx + wet * 0.9
    return master(mix, -16.5, -1.8)


def tick_click(rng, f, dur=0.05):
    n = sec(dur)
    t = np.arange(n) / SR
    x = bp(np.pad(noise(n, rng), (0, 512)), f * .7, f * 2.2, 2)[:n] * np.exp(-t / 0.004)
    x += np.sin(2 * np.pi * f * t) * np.exp(-t / 0.006) * .5
    return stereo(x * 0.9)


# ================================================================= SFX
def sfx_buf(dur, tail=3.0):
    return silence(sec(dur + tail))


def finish_sfx(x, dur, target=-15.0, ceil=-1.8, fout=0.05):
    x = x[:sec(dur)]
    x = hp(x, 30, 1)
    x = x * db(target - lufs_short(x))
    x = limiter(x, ceil, 4.0)
    return fade(x, 0.002, fout)


def lufs_short(x):
    return -0.691 + 10 * np.log10(max(((x ** 2).mean(0)).sum(), 1e-12))


def sfx_open():
    rng = rng_for("open")
    dur = 2.5
    b = sfx_buf(dur)
    n = sec(1.1)
    u = np.linspace(0, 1, n)
    w = np.stack([noise(n, rng), noise(n, rng)], axis=1)
    w = sweep_lp(w, 250 * (16000 / 250) ** (u ** 2.2), 2, 10) * (u ** 2.0)[:, None] * 1.6
    place(b, 0, w, 0.9, False)
    t_hit = sec(1.1)
    place(b, t_hit, impact(rng, 2.0, 100, 38, 1.0), 0.95, False)
    place(b, t_hit, cymbal(rng, 2.0, 3500), 0.5, False)
    for i, m in enumerate((60, 67, 71, 74, 79, 83)):     # Cmaj9-ish bright chord
        y = supersaw(mtof(m + (12 if i > 3 else 0)), 1.9, rng, voices=7, detune=16, spread=.95)
        y *= adsr(len(y), 0.015, .6, .55, 1.0)[:, None]
        place(b, t_hit, y, 0.2, False)
    # soft rising sweep pad into the hit
    p = supersaw(mtof(55), 1.2, rng, voices=5, detune=18, spread=.9)
    p *= (np.linspace(0, 1, len(p)) ** 2)[:, None] * 0.25
    place(b, sec(0.0), p, 1.0, False)
    ir = make_ir(2.0, rng, damp=7500)
    b = b + reverb(b, ir, False) * 0.45
    return finish_sfx(b, dur, -14.5, -2.5, 0.35)


def sfx_anticipation():
    rng = rng_for("anticipation")
    dur = 2.7
    n = sec(dur)
    x = riser(n, rng, 280, 15000, curve=2.2, tone=(140, 1500), amp_curve=2.4) * 1.1
    # shimmering fifth cluster building up
    u = np.linspace(0, 1, n)
    for i, m in enumerate((57, 64, 69)):
        f = mtof(m) * (1 + 0.5 * u ** 3 * (i == 2))
        s = stereo(saw(f, n, rng.random()) + saw(f * 1.006, n, rng.random()), (-.5, 0, .5)[i])
        x += lp(s, 2500, 2) * (u ** 2.5)[:, None] * 0.18
    # decelerating ticks: gaps grow as the reel slows
    tkc = tick_click(rng, 2600, 0.04)
    N = 22
    for k in range(N):
        v = k / (N - 1)
        t_k = 2.62 * (1 - (1 - v) ** 2.1)
        place(x, sec(t_k), tkc, 0.25 + 0.5 * (u[min(sec(t_k), n - 1)]), False)
    x = hp(x, 90, 1)
    # final peak: normalise so the last 60 ms is the loudest region
    x = x * db(-15 - lufs_short(x))
    x = limiter(x, -2.5, 3.0)
    x[-sec(0.006):] *= np.linspace(1, 0, sec(0.006))[:, None]
    return x


def sfx_tick():
    rng = rng_for("tick")
    n = sec(0.06)
    t = np.arange(n) / SR
    x = bp(np.pad(noise(n, rng), (0, 512)), 1800, 6500, 2)[:n] * np.exp(-t / 0.005)
    x += np.sin(2 * np.pi * 1150 * t) * np.exp(-t / 0.008) * .45
    x *= np.clip(t / 0.0006, 0, 1)
    x = x / np.abs(x).max() * db(-4.0)
    x *= np.where(t > 0.05, np.clip((0.06 - t) / 0.01, 0, 1), 1)
    return np.stack([x, x], axis=1)


def sfx_reveal():
    rng = rng_for("reveal")
    dur = 1.6
    b = sfx_buf(dur)
    place(b, 0, impact(rng, 1.5, 110, 45, 0.9), 0.9, False)
    sh = hp(np.pad(noise(sec(1.4), rng), (0, 2048)), 5500, 2)[:sec(1.4)] * np.exp(-np.arange(sec(1.4)) / SR / .45)
    place(b, sec(0.02), np.stack([sh, np.roll(sh, 40)], 1), 0.35, False)
    for i, m in enumerate((67, 72, 76)):    # rising G-C-E stab, last held
        d = 0.18 if i < 2 else 1.1
        y = supersaw(mtof(m), d + 0.2, rng, voices=7, detune=15, spread=.9)
        y *= adsr(len(y), .004, .12 if i < 2 else .5, .3 if i < 2 else .45, .15 if i < 2 else .7)[:, None]
        place(b, sec(0.1 + i * 0.11), y, 0.30, False)
    for m in (84, 88, 91):
        y = stereo(sine(mtof(m), sec(0.9))) * np.exp(-np.arange(sec(0.9)) / SR / 0.25)[:, None]
        place(b, sec(0.34), y, 0.07, False)
    b = b + reverb(b, make_ir(1.4, rng, damp=8000), False) * 0.5
    return finish_sfx(b, dur, -14.5, -1.8, 0.25)


def sfx_celebrate():
    rng = rng_for("celebrate")
    dur = 2.8
    b = sfx_buf(dur)
    place(b, 0, impact(rng, 1.6, 130, 52, 0.7), 0.7, False)
    # crowd-like swell: band noise, slow-ish AM
    nn = sec(2.6)
    c = np.stack([noise(nn, rng), noise(nn, rng)], axis=1)
    c = bp(c, 450, 3500, 2)
    am = 0.6 + 0.4 * lp(noise(nn, rng) * 30, 6.0, 1)
    am /= np.abs(am).max() / 1.0
    u = np.linspace(0, 1, nn)
    cenv = np.minimum(u / 0.45, 1) ** 1.5 * np.clip((1 - u) / 0.45, 0, 1) ** 1.3
    place(b, sec(0.05), c * (np.abs(am) * cenv)[:, None] * 0.9, 0.5, False)
    # major arpeggio fanfare D-F#-A-D-F#-A
    arp = (62, 66, 69, 74, 78, 81, 86)
    for i, m in enumerate(arp):
        d = 0.16 if i < len(arp) - 1 else 1.5
        y = supersaw(mtof(m), d + .3, rng, voices=7, detune=14, spread=.9)
        y *= adsr(len(y), .003, .1, .35 if i == len(arp) - 1 else .1, .1 if i < len(arp) - 1 else .9)[:, None]
        place(b, sec(0.12 + i * 0.075), y, 0.26, False)
    for m in (62, 69, 74, 78, 81):
        y = supersaw(mtof(m), 1.9, rng, voices=5, detune=16, spread=.9)
        y *= adsr(len(y), .02, .6, .5, 1.0)[:, None]
        place(b, sec(0.66), y, 0.16, False)
    # sparkle: random high bell pings
    for k in range(34):
        tt = 0.1 + rng.random() * 2.0
        f = mtof(rng.choice([86, 90, 93, 98, 102, 105]))
        nn2 = sec(0.35)
        tm = np.arange(nn2) / SR
        y = (np.sin(2 * np.pi * f * tm) + .4 * np.sin(2 * np.pi * f * 2.76 * tm)) * np.exp(-tm / 0.09)
        place(b, sec(tt), stereo(y, rng.uniform(-1, 1)), 0.05 + 0.05 * rng.random(), False)
    b = b + reverb(b, make_ir(1.9, rng, damp=9000), False) * 0.42
    return finish_sfx(b, dur, -14.0, -1.8, 0.6)


def sfx_finalize():
    rng = rng_for("finalize")
    dur = 4.5
    b = sfx_buf(dur, 3.5)
    tim = timpani(mtof(43), rng, 1.8)
    tim2 = timpani(mtof(50), rng, 1.8)
    # timpani roll, crescendo (0-1.9s)
    nroll = 32
    for j in range(nroll):
        v = j / (nroll - 1)
        place(b, sec(0.05 + 1.85 * v ** 0.85), tim if j % 3 else tim2, 0.12 + 0.6 * v ** 1.3, False)
    # brass fanfare: Bb  Bb->D->F | Eb(II)  -> big Bb major chord on 2.05s
    seq = [(0.15, (58, 65), 0.5), (0.7, (62, 69), 0.5), (1.25, (65, 72), 0.6), (1.85, (58, 62, 65, 70, 74, 77), 2.4)]
    uu = []
    for (t, notes, d) in seq:
        big = d > 1
        for m in notes:
            y = supersaw(mtof(m), d + .6, rng, voices=5, detune=9, spread=.6, vib=.003)
            y *= adsr(len(y), .05 if not big else .12, .3, .8, .5 if not big else 1.6)[:, None]
            y = sweep_lp(y, np.geomspace(500, 5200 if big else 3200, len(y)), 2, 6)
            place(b, sec(t), y, 0.3 if not big else 0.24, False)
    # strings pad under final chord
    for m in (46, 53, 58, 65, 70, 74):
        y = supersaw(mtof(m), 3.2, rng, voices=5, detune=13, spread=.9, vib=.002)
        y *= adsr(len(y), .35, .5, .85, 1.6)[:, None]
        place(b, sec(1.85), lp(y, 4500, 2), 0.2, False)
    place(b, sec(1.85), cymbal(rng, 3.2, 3800), 0.55, False)
    place(b, sec(1.85), impact(rng, 2.4, 90, 38, .9), 0.8, False)
    place(b, sec(1.85), timpani(mtof(46), rng, 2.0), 0.95, False)
    # tail shimmer
    sh = hp(np.pad(noise(sec(2.0), rng), (0, 2048)), 6000, 2)[:sec(2.0)] * np.exp(-np.arange(sec(2.0)) / SR / .8)
    place(b, sec(1.95), np.stack([sh, np.roll(sh, 77)], 1), 0.2, False)
    b = b + reverb(b, make_ir(2.8, rng, damp=5500), False) * 0.5
    return finish_sfx(b, dur, -14.0, -1.8, 1.2)


# =================================================================== IO
BGM = {"championship": bgm_championship, "arena": bgm_arena, "suspense": bgm_suspense}
SFX = {"open": sfx_open, "anticipation": sfx_anticipation, "tick": sfx_tick,
       "reveal": sfx_reveal, "celebrate": sfx_celebrate, "finalize": sfx_finalize}


def write_mp3(path, x):
    sf.write(path, np.clip(x, -1, 1).astype("float32"), SR, format="MP3",
             bitrate_mode="CONSTANT", compression_level=MP3_LEVEL)


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    only = set(filter(None, a.only.split(",")))
    manifest_path = os.path.join(a.out, "manifest.json")
    man = {"version": 1, "generator": GENERATOR, "seed": SEED, "sample_rate": SR, "bgm": {}, "sfx": {}}
    if only and os.path.exists(manifest_path):
        man = json.load(open(manifest_path))
    for kind, table, prefix in (("bgm", BGM, "bgm-"), ("sfx", SFX, "sfx-")):
        for key, fn in table.items():
            if only and key not in only:
                continue
            print("rendering", prefix + key, flush=True)
            x = fn()
            assert np.isfinite(x).all()
            fname = f"{prefix}{key}.mp3"
            p = os.path.join(a.out, fname)
            write_mp3(p, x)
            ent = {"file": fname, "duration": round(len(x) / SR, 3), "bytes": os.path.getsize(p), "sha256": sha(p)}
            if kind == "bgm":
                ent["loop"] = True
            if key == "tick":
                wp = os.path.join(a.out, "sfx-tick.wav")
                sf.write(wp, x[:, 0], SR, subtype="PCM_16")
                ent["fallback_wav"] = {"file": "sfx-tick.wav", "bytes": os.path.getsize(wp), "sha256": sha(wp)}
            man[kind][key] = ent
    man["bgm"] = {k: man["bgm"][k] for k in BGM if k in man["bgm"]}
    man["sfx"] = {k: man["sfx"][k] for k in SFX if k in man["sfx"]}
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(man, f, indent=2)
        f.write("\n")
    write_license(a.out, man)
    print("done")


def write_license(out, man):
    lines = [
        "# OwnLobby Live Draw audio - licence and provenance", "",
        "All audio in this directory is **original**. It was composed and synthesised algorithmically by the",
        f"OwnLobby project's generator script (`{GENERATOR}`, deterministic seed {SEED}).",
        "No samples, loops, recordings, presets or any third-party material were used or processed.",
        "The only inputs are mathematical oscillators, noise generators, filters and reverbs written in that script.", "",
        "Released for use in OwnLobby. The project owner may relicense these files.", "",
        "Regenerate: `python scripts/audio/render_draw_audio.py --out static/tournaments/draw/audio`",
        "(Python 3 with `numpy` and `soundfile`/libsndfile >= 1.1; MP3 bytes can differ slightly across platforms/library versions.)", "",
        "| File | Bytes | SHA-256 |", "|---|---|---|",
    ]
    for kind in ("bgm", "sfx"):
        for k, e in man[kind].items():
            lines.append(f"| {e['file']} | {e['bytes']} | `{e['sha256']}` |")
            if "fallback_wav" in e:
                w = e["fallback_wav"]
                lines.append(f"| {w['file']} | {w['bytes']} | `{w['sha256']}` |")
    lines += ["", "`manifest.json` in this directory lists the same hashes plus durations."]
    with open(os.path.join(out, "LICENSE-AUDIO.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
