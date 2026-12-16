#!/usr/bin/env python3
"""Analyze rendered OwnLobby Live Draw audio assets.

Usage:
    python scripts/audio/analyze_draw_audio.py --dir static/tournaments/draw/audio

Prints per-file duration, file size, peak dBFS, RMS dBFS, estimated tempo (BPM)
and onset rate (onsets/s), spectral centroid (Hz), loop-seam discontinuity
(last 10 ms vs first 10 ms for BGM), and a pairwise spectral-distance matrix
between the three BGM tracks.
"""
import argparse
import json
import os
import sys

import numpy as np
import soundfile as sf


BGM_ORDER = ["bgm-championship.mp3", "bgm-arena.mp3", "bgm-suspense.mp3"]
SFX_ORDER = [
    "sfx-open.mp3",
    "sfx-anticipation.mp3",
    "sfx-tick.mp3",
    "sfx-reveal.mp3",
    "sfx-celebrate.mp3",
    "sfx-finalize.mp3",
]


def to_mono(x):
    if x.ndim == 1:
        return x.astype(np.float64)
    return x.mean(axis=1).astype(np.float64)


def dbfs(val):
    return 20.0 * np.log10(max(float(val), 1e-12))


def stft_mag(mono, sr, n_fft=2048, hop=512):
    if len(mono) < n_fft:
        mono = np.pad(mono, (0, n_fft - len(mono)))
    n_frames = 1 + (len(mono) - n_fft) // hop
    win = np.hanning(n_fft)
    idx = np.arange(n_fft)[None, :] + np.arange(n_frames)[:, None] * hop
    frames = mono[idx] * win[None, :]
    mag = np.abs(np.fft.rfft(frames, axis=1))
    freqs = np.fft.rfftfreq(n_fft, 1.0 / sr)
    return mag, freqs


def spectral_centroid(mag, freqs):
    frame_energy = mag.sum(axis=1)
    active = frame_energy > (frame_energy.max() * 1e-3 + 1e-12)
    if not np.any(active):
        return 0.0
    centroids = (mag[active] * freqs[None, :]).sum(axis=1) / frame_energy[active]
    weights = frame_energy[active]
    return float(np.sum(centroids * weights) / np.sum(weights))


def onset_and_tempo(mono, sr, is_bgm=False):
    n_fft = 1024
    hop = 256
    mag, _ = stft_mag(mono, sr, n_fft=n_fft, hop=hop)
    # Log-compressed spectral flux
    log_mag = np.log1p(10.0 * mag)
    diff = np.maximum(np.diff(log_mag, axis=0), 0.0)
    flux = diff.sum(axis=1)
    fps = sr / hop
    if len(flux) < 4 or flux.max() <= 1e-9:
        return 0.0, None

    # Normalize flux and pick onset peaks
    f_norm = flux / (flux.max() + 1e-12)
    # Local adaptive threshold (moving mean over ~0.2s)
    win = max(3, int(round(0.2 * fps)))
    kernel = np.ones(win) / win
    local_mean = np.convolve(f_norm, kernel, mode="same")
    thresh = local_mean + 0.12
    min_gap = max(1, int(round(0.05 * fps)))  # 50 ms refractory
    peaks = []
    last = -min_gap
    for i in range(1, len(f_norm) - 1):
        if (
            f_norm[i] > thresh[i]
            and f_norm[i] >= f_norm[i - 1]
            and f_norm[i] > f_norm[i + 1]
            and (i - last) >= min_gap
        ):
            peaks.append(i)
            last = i

    dur = len(mono) / sr
    onset_rate = len(peaks) / max(dur, 1e-6)

    bpm = None
    if is_bgm and len(flux) > int(2.0 * fps):
        f_centered = flux - flux.mean()
        n = 1 << int(np.ceil(np.log2(2 * len(f_centered))))
        F = np.fft.rfft(f_centered, n=n)
        ac = np.fft.irfft(F * np.conj(F), n=n)[: len(f_centered)]
        if ac[0] > 0:
            ac /= ac[0]
        # Search lag range corresponding to 75..155 BPM
        lo_lag = max(1, int(np.floor(fps * 60.0 / 155.0)))
        hi_lag = min(len(ac) - 1, int(np.ceil(fps * 60.0 / 75.0)))
        if hi_lag > lo_lag:
            sub = ac[lo_lag : hi_lag + 1]
            best_lag = lo_lag + int(np.argmax(sub))
            # Parabolic interpolation around best_lag
            if 0 < best_lag < len(ac) - 1:
                y0, y1, y2 = ac[best_lag - 1], ac[best_lag], ac[best_lag + 1]
                denom = y0 - 2 * y1 + y2
                delta = 0.5 * (y0 - y2) / denom if abs(denom) > 1e-12 else 0.0
                best_lag = best_lag + np.clip(delta, -0.5, 0.5)
            bpm = float(60.0 * fps / best_lag)

    return float(onset_rate), bpm


def band_profile(mono, sr, n_bands=32):
    mag, freqs = stft_mag(mono, sr, n_fft=4096, hop=1024)
    power = (mag ** 2).mean(axis=0)
    edges = np.geomspace(30.0, min(16000.0, sr * 0.48), n_bands + 1)
    vec = np.zeros(n_bands, dtype=np.float64)
    for i in range(n_bands):
        mask = (freqs >= edges[i]) & (freqs < edges[i + 1])
        if np.any(mask):
            vec[i] = power[mask].mean()
    # Log-energy profile normalized to unit L2 norm + probability distribution
    log_vec = np.log10(vec + 1e-12)
    log_vec -= log_vec.min()
    norm = np.linalg.norm(log_vec)
    unit_vec = log_vec / norm if norm > 0 else log_vec
    prob = vec / (vec.sum() + 1e-12)
    return unit_vec, prob


def loop_seam_metrics(x, sr, window_ms=10.0):
    """Compare last 10 ms and first 10 ms of a stereo/mono loop."""
    n = max(1, int(round(sr * window_ms / 1000.0)))
    head = x[:n].astype(np.float64)
    tail = x[-n:].astype(np.float64)
    head_rms = float(np.sqrt(np.mean(head ** 2)))
    tail_rms = float(np.sqrt(np.mean(tail ** 2)))
    rms_diff_db = abs(dbfs(tail_rms) - dbfs(head_rms))
    # Direct wrap step between last sample and first sample
    boundary_jump = float(np.max(np.abs(x[0].astype(np.float64) - x[-1].astype(np.float64))))
    # Windowed waveform RMS difference (tail vs head)
    wave_diff_rms = float(np.sqrt(np.mean((tail - head) ** 2)))
    return {
        "window_ms": window_ms,
        "head_rms_dbfs": round(dbfs(head_rms), 2),
        "tail_rms_dbfs": round(dbfs(tail_rms), 2),
        "rms_diff_db": round(rms_diff_db, 2),
        "boundary_jump_lin": round(boundary_jump, 6),
        "boundary_jump_dbfs": round(dbfs(boundary_jump), 2),
        "window_diff_rms_dbfs": round(dbfs(wave_diff_rms), 2),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--dir",
        default=os.path.join("static", "tournaments", "draw", "audio"),
        help="Directory containing rendered audio files",
    )
    args = ap.parse_args()
    audio_dir = args.dir

    files = [f for f in BGM_ORDER + SFX_ORDER if os.path.exists(os.path.join(audio_dir, f))]
    if not files:
        print(f"No audio files found in {audio_dir}", file=sys.stderr)
        sys.exit(1)

    print(f"=== OwnLobby Live Draw Audio Analysis ({audio_dir}) ===\n")
    header = (
        f"{'File':<22} {'Size(KB)':>8} {'Dur(s)':>7} {'Peak(dB)':>9} "
        f"{'RMS(dB)':>8} {'BPM':>6} {'Onset/s':>8} {'Centroid(Hz)':>13}"
    )
    print(header)
    print("-" * len(header))

    bgm_profiles = {}
    bgm_seams = {}
    total_bytes = 0

    for fname in files:
        path = os.path.join(audio_dir, fname)
        size_b = os.path.getsize(path)
        total_bytes += size_b
        x, sr = sf.read(path, always_2d=True)
        mono = to_mono(x)
        dur = len(x) / sr
        peak_db = dbfs(np.max(np.abs(x)))
        rms_db = dbfs(np.sqrt(np.mean(x ** 2)))
        is_bgm = fname.startswith("bgm-")
        onset_rate, bpm = onset_and_tempo(mono, sr, is_bgm=is_bgm)
        mag, freqs = stft_mag(mono, sr)
        centroid = spectral_centroid(mag, freqs)
        bpm_str = f"{bpm:6.1f}" if bpm is not None else "   n/a"
        print(
            f"{fname:<22} {size_b / 1024:8.1f} {dur:7.3f} {peak_db:9.2f} "
            f"{rms_db:8.2f} {bpm_str} {onset_rate:8.2f} {centroid:13.1f}"
        )
        if is_bgm:
            bgm_profiles[fname] = band_profile(mono, sr)
            bgm_seams[fname] = loop_seam_metrics(x, sr, 10.0)

    # Include any extra shipped files (e.g., sfx-tick.wav, manifest.json, LICENSE-AUDIO.md)
    all_shipped = 0
    for entry in os.listdir(audio_dir):
        p = os.path.join(audio_dir, entry)
        if os.path.isfile(p):
            all_shipped += os.path.getsize(p)

    print(f"\nTotal MP3 size:     {total_bytes / (1024 * 1024):.3f} MB ({total_bytes:,} bytes)")
    print(f"Total shipped dir:  {all_shipped / (1024 * 1024):.3f} MB ({all_shipped:,} bytes)")

    print("\n=== BGM Loop-Seam Discontinuity (Last 10 ms vs First 10 ms, decoded MP3) ===")
    for fname in BGM_ORDER:
        if fname not in bgm_seams:
            continue
        m = bgm_seams[fname]
        print(
            f"  {fname:<22} head={m['head_rms_dbfs']:>6.2f} dBFS  tail={m['tail_rms_dbfs']:>6.2f} dBFS  "
            f"|diff|={m['rms_diff_db']:>5.2f} dB  step={m['boundary_jump_lin']:.6f} ({m['boundary_jump_dbfs']:.2f} dBFS)  "
            f"win_diff_rms={m['window_diff_rms_dbfs']:.2f} dBFS"
        )

    print("\n=== Pairwise Spectral-Distance Matrix (BGM, 32 log-frequency bands 30 Hz - 16 kHz) ===")
    names = [f for f in BGM_ORDER if f in bgm_profiles]
    short = [n.replace("bgm-", "").replace(".mp3", "") for n in names]

    print("Cosine distance on log-band spectra (0 = identical, larger = more distinct):")
    print(f"{'':<14}" + "".join(f"{s:>14}" for s in short))
    for i, ni in enumerate(names):
        row = f"{short[i]:<14}"
        ui, _ = bgm_profiles[ni]
        for j, nj in enumerate(names):
            uj, _ = bgm_profiles[nj]
            cos_dist = float(1.0 - np.clip(np.dot(ui, uj), -1.0, 1.0))
            row += f"{cos_dist:14.4f}"
        print(row)

    print("\nJensen-Shannon divergence on linear band energy distribution (0 = identical, ln(2)=0.693 max):")
    print(f"{'':<14}" + "".join(f"{s:>14}" for s in short))
    for i, ni in enumerate(names):
        row = f"{short[i]:<14}"
        _, pi = bgm_profiles[ni]
        for j, nj in enumerate(names):
            _, pj = bgm_profiles[nj]
            m_dist = 0.5 * (pi + pj)
            kl1 = np.sum(pi * np.log((pi + 1e-12) / (m_dist + 1e-12)))
            kl2 = np.sum(pj * np.log((pj + 1e-12) / (m_dist + 1e-12)))
            jsd = float(0.5 * (kl1 + kl2))
            row += f"{jsd:14.4f}"
        print(row)


if __name__ == "__main__":
    main()
