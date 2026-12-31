# 3-Way Technical Benchmark Report (v3 — Randomized, `N=5`)

**Date:** `2026-12-31`  
**Raw Telemetry:** [`results_v3.json`](results_v3.json) (harness: [`harness_v3.py`](harness_v3.py), `total_wall_s: 1062.1s`)  
**Contenders (Windows 11 x86-64):**
- **`mhb.exe`** (`mediahub-blood`, Blood `0.0.28`, AWS-LC TLS 1.3): **`4,344,320 B` (`4.14 MiB`)** (`mhb-tui.verify.exe`: `4,893,184 B` / `4.67 MiB`; `mhb-launcher.exe`: `123,392 B` / `120.5 KiB` stub)
- **`mh.exe`** (`mediahub-rs`, Rust `1.100.1`, `v0.2.0-beta.2` + hardening): **`9,803,264 B` (`9.35 MiB`)** (`mh-tui.exe`: `10,072,576 B` / `9.61 MiB`; `mh-launcher.exe`: `1,943,040 B` / `1.85 MiB`)
- **`yt-dlp.exe`** (Python 3.14 shim `108,353 B`, external Python runtime excluded)

> **Methodology improvements over v2 (`results.json`):** Contender order is **randomized/interleaved per trial** (`RNG seed 20261231`), `N=5` trials for extraction/search/browse/audio downloads (reporting `p50` / `p95` / `min` / `max`), true **cold-start (run 1)** separated from **warm `p50`/`p95`**, uniform `sb*` storyboard filtering on **all** videos (including `-H0R6mmfA80`), `--embed-chapters` exercised on `0e3GPea1Tyg` (7 real chapters), `--weak-pc` + `-f` verified to avoid AV1, `--skip-download --write-subs` tested on both, non-canonical IPv4/IPv6 SSRF + `ALL_PROXY` tested, local `ffmpeg` copy-mux baseline isolated from live CDN wall time, and `interrupt_resume` graded **strictly by harness outcome** (zero manual overrides).

---

## 1. Binary Size & Startup Latency (True Cold vs. Warm, Randomized)

| Metric | `mhb.exe` (Blood) | `mh.exe` (Rust) | `yt-dlp.exe` (Python) |
| --- | :---: | :---: | :---: |
| CLI binary size | **4.14 MiB** | 9.35 MiB | 108 KiB shim* |
| TUI binary size | **4.67 MiB**† | 9.61 MiB | N/A |
| `--version` cold (run 1) | **41.6 ms** | 622.2 ms‡ | 1,360.1 ms |
| `--version` warm `p50` / `p95` (runs 2–10) | **7.2 / 9.4 ms** | 8.4 / 12.2 ms | 1,057.7 / 1,365.5 ms |

\* Excludes Python 3.14 interpreter & site-packages.  
† Size of freshly built `mhb-tui.verify.exe` (earlier running `mhb-tui.exe` PID `15304` was `4,867,584 B` and left untouched during benchmark). Note `mhb.exe` lacks HTTP/HTTPS/SOCKS proxy transport, `--cookies-from-browser`, concurrent range workers, and `update`.  
‡ First run immediately after fresh release compilation (Windows Defender cold PE scan).

---

## 2. Randomized `N=5` Network Latency & Extraction Recall

| Benchmark (`N=5` interleaved) | `mhb.exe` `p50` (`p95`) | `mh.exe` `p50` (`p95`) | `yt-dlp.exe` `p50` (`p95`) | OK |
| --- | :---: | :---: | :---: | :---: |
| `info dQw4w9WgXcQ --json` | 2,466.7 ms (4,379.4) | **1,606.0 ms** (2,369.7) | 6,488.2 ms (6,637.0) | 5/5 each |
| `search "الوايلي"` (Arabic) | **1,256.0 ms** (1,571.5) | 1,276.5 ms (1,383.5) | 2,764.2 ms (2,833.1) | 5/5 each (10 items) |
| `search "big buck bunny 4k"` | 1,094.2 ms (1,240.4) | **1,030.6 ms** (1,498.6) | 2,590.2 ms (2,855.3) | 5/5 each (10 items) |
| `browse` playlist (6 items) | **524.6 ms** (547.8) | 638.4 ms (874.2) | 2,876.1 ms (3,691.8) | 5/5 each (6 items) |
| `download bestaudio[ext=m4a]` | 7,362.7 ms (8,430.5) | **4,890.7 ms** (6,233.6) | 8,369.6 ms (12,295.7) | 5/5 each |

**Uniform Storyboard-Filtered Format Recall (no `sb*`):**
- `dQw4w9WgXcQ`: `yt-dlp = 44`, **`mhb = 44 (100.0%, dup_ids=0, likes=19,607,567, subs=161)`**, **`mh = 44 (100.0%, dup_ids=0, likes=19,607,567, subs=161)`**.
- `-H0R6mmfA80` (dash-leading ID): `yt-dlp = 44`, **`mhb = 44 (100.0%, dup_ids=0, likes=2,014)`**, **`mh = 44 (100.0%, dup_ids=0, likes=2,014)`**.
- `0e3GPea1Tyg` (multi-audio/DRC): **`mhb = 200 formats, 7 chapters, 20,271,968 likes`**, **`mh = 200 formats, 7 chapters, 20,271,968 likes`**.

---

## 3. Security & Hardening Checks

| Check | `mhb.exe` (Blood) | `mh.exe` (Rust) |
| --- | :---: | :---: |
| All 12 hostile/SSRF inputs (`file://`, `169.254.169.254`, `168.63.129.16`, `[::ffff:a9fe:a9fe]`, `[0:0:0:0:0:0:0:0001]`, `0177.0.0.1`, `0x7f000001`, `2130706433`, `127.1`, `localhost`, `127.0.0.1.nip.io`, `../secret`) | **12/12 clean fail (`rc=2`)** | **12/12 clean fail (`rc=2`)** |
| Live loopback HTTP secret server | **Blocked (`rc=2`)** | **Blocked (`rc=2`)** |
| `ALL_PROXY=http://127.0.0.1:9` | **Fail-closed (`rc=3`, 10.4 ms)** | **Proxied & failed fast (`rc=3`, 4,087.5 ms)** |
| Proxy password redacted in error (`--proxy http://alice:TOPSECRET@...`) | **Pass (`TOPSECRET` absent)** | Supported |
| Traversal output template (`-o ../evil.%(ext)s`) | **Blocked (`rc=2`)** | **Blocked (`rc=1`)** |
| `--json` stderr ANSI-free | **Pass (`has_ansi: false`)** | **Pass (`has_ansi: false`)** |

---

## 4. Downloads, Native Mux (No `ffmpeg`), Feature Correctness & Reliability

- **Local pure `ffmpeg -c copy` mux baseline** (360p MP4+M4A pre-downloaded): **`102.8 ms`** (`9,174,828 B`). Live 12–19 s adaptive download+mux times are ~99% CDN download, not mux overhead.
- **Native WebM mux (no `ffmpeg`, `N=2` randomized):** `mhb` **2/2 pass** (`17.3 s / 18.8 s`, `9,448,403 B`, `vp9+opus`, `213.08 s`); `mh` **2/2 pass** (`13.5 s / 16.9 s`, `9,448,365 B`, `vp9+opus`, `213.08 s`).
- **Native MP4 mux (no `ffmpeg`, `N=2` randomized):**
  - `mh`: **2/2 pass** (`12.7 s / 12.9 s`, `9,107,145 B`, `av1+aac`, `213.09 s`).
  - `yt-dlp`: `rc=0` both runs, **`0 B` merged `v.mp4`** (cannot merge without `ffmpeg`).
  - `mhb` **in `results_v3.json`:** **Failed both runs (`rc=6`, fallback to `ffmpeg`)** — caught a real regression where placing `is_default_audio` above `bitrate_bps` in `selector_expr.blood` caused HLS `233`/`234` (ADTS/ID3, `bitrate=None`, `default=true`) to beat direct fMP4 `140` (129 kbps). **Fixed immediately** by ranking `bitrate_bps` and `!is_hls` above `is_default_audio` (regression test added) and **re-verified live**: `mhb.exe` with `PATH=C:\Windows\System32` returned **`rc=0`, `9,107,065 B`, `av1+aac`, `213.09 s`** (47 s).
- **`--skip-download --write-subs`:**
  - `mhb`: **Pass (`rc=0`, 2 `.vtt` files with cues, 0 media files)**.
  - `mh` **in `results_v3.json`:** **Timed out (`rc=-1`)** after writing both `.vtt` files — caught a real deadlock where `tx` was not dropped before `progress_task.await` under `skip_download`. **Fixed immediately** (`drop(tx);` in `cmd_download.rs:437`) and **re-verified live**: **`rc=0` (13 s), `s.en.vtt` (4,263 B) + `s.en.auto.vtt` (14,807 B), 0 media files**.
- **`--weak-pc -f "bestvideo[height<=720]+bestaudio"`:** Both **Pass** (`avoided_av1: true` — both downloaded `video:vp9` + `audio:opus`, `21,122,678 B`; `mh` `36.2 s`, `mhb` `78.1 s`).
- **`--embed-chapters` on `0e3GPea1Tyg` (real 7-chapter video):** Both **Pass** (**7/7 chapters embedded**; `mhb` `129.0 s` / `76,969,618 B`, `mh` `144.0 s` / `76,970,839 B`).
- **Absolute Windows `-o` path (`C:\...`):** Both **Pass (`rc=0`)**.
- **`interrupt_resume` (strict harness outcome, randomized order, no manual override):**
  - `mh`: **Pass (`rc=0`, 39.0 s, `21,014,640 B`, `av1+aac`, `213.09 s`)**.
  - `mhb`: **Pass (`rc=0`, 49.0 s, `18,909,316 B`, `av1+aac`, `213.07 s`)**.
- **Unit test suites:**
  - `mediahub-blood`: **`26/26 passed`** (`blood test` rc=0, 5.26 s).
  - `mediahub-rs` (Windows default features): **`229/229 passed`** (`5` cache, `35` cli, `24` core, `63` dl, `1` launcher, `11` mux, `21` net, `49` youtube, `19` tui, `1` types).

---

## 5. Honest Remaining Gaps

- **`mediahub-blood` (`mhb`):** No proxy tunneling (fails closed), sequential direct chunk downloads (visible on 720p+ files), no HLS segment-level resume across crashes (streams O(1) RAM with `sync(.Ordered)`), native muxers still buffer full tracks in RAM and omit MP4 interleaving/`edts`/`tfdt`, sequential `/next` fetch (~0.86 s slower `info p50` than `mh`), no `--cookies-from-browser`, no `mh update`, no Sixel thumbs in `mhb-tui`, no JS decipher, `-f all` picks first match, `-S hdr`/`quality` unimplemented, `mh_launcher` is a stub.
- **`mediahub-rs` (`mh`):** MP4 muxer still writes non-interleaved tracks without `edts` in `mvhd` or `tfdt` decoding-time shift; WebM `SeekHead` >96 B fallback; per-invocation `RateLimiter` allows 2× under concurrent `VideoAndAudio`; VOD/live-segment HLS missing 403/410 URL refresh; `browse.rs` missing `locale` & search/playlist continuation cycle checks; `mh-tui` lacks `worker.rs` tests; YouTube-only scope; experimental QuickJS decipherer off by default.
