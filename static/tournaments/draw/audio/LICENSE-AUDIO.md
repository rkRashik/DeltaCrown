# OwnLobby Live Draw audio - licence and provenance

All audio in this directory is **original**. It was composed and synthesised algorithmically by the
OwnLobby project's generator script (`scripts/audio/render_draw_audio.py`, deterministic seed 20260101).
No samples, loops, recordings, presets or any third-party material were used or processed.
The only inputs are mathematical oscillators, noise generators, filters and reverbs written in that script.

Released for use in OwnLobby. The project owner may relicense these files.

Regenerate: `python scripts/audio/render_draw_audio.py --out static/tournaments/draw/audio`
(Python 3 with `numpy` and `soundfile`/libsndfile >= 1.1; MP3 bytes can differ slightly across platforms/library versions.)

| File | Bytes | SHA-256 |
|---|---|---|
| bgm-championship.mp3 | 1002683 | `f83f995908d1773ade6d706143da32a6b88196fe5450b3de85cbe29b7d96facd` |
| bgm-arena.mp3 | 991816 | `206d1f582d06705e90939c37006043efdff6c9bbb5cfa0123b765b4b59c7c5fc` |
| bgm-suspense.mp3 | 922434 | `bc72665bd846124145e7b49f81478750e8682d65dfd0849744454ae69b1e531e` |
| sfx-open.mp3 | 40959 | `67a7f39bf1794cadd5a204e79d1d52d6144047bfd4b83424d222687dbb6eb871` |
| sfx-anticipation.mp3 | 44302 | `bb206a0ae03e652db9479d6ab0b5b6e2e70b1548680ffe390233d53be5fd5e7f` |
| sfx-tick.mp3 | 2088 | `c5a3688d4832d3dc0a1eed18710b78cc6bcd87a2caf8203758f8d786b99fc375` |
| sfx-tick.wav | 5336 | `eb784452ad29e4f7a30cd9d98fb00360aa24efce64c64907332f099a82cd5c54` |
| sfx-reveal.mp3 | 26748 | `78dc8dbed340b0d21db290ef60dfc1e3e3e7b738d0e6a941b35d44cc9e291e2c` |
| sfx-celebrate.mp3 | 45974 | `2a49fd11fd4734829a9e1277315f16b37f8dfb186ffb626f82d8794d0fc720c7` |
| sfx-finalize.mp3 | 73141 | `037c69ad7043c734856a3f0556b56e664f5390c6def5c4711570c199f926a9d8` |

`manifest.json` in this directory lists the same hashes plus durations.
