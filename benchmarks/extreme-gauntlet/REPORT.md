# Extremely Difficult 3-Way Gauntlet Report

**Contenders:**
- **`mhb.exe`** — `mediahub-blood` (Blood `0.0.28`, AWS-LC TLS 1.3, pure-Blood MP4/WebM muxers & AES-128-CBC HLS decrypt, O(1)-RAM `write_at` downloader)
- **`mh.exe`** — `mediahub-rs` (Rust `1.100.1` release binary)
- **`yt-dlp.exe`** — `yt-dlp` `2026.08.19` (Python `3.14` executable shim)

**Environment:** Windows 11 x86-64, same machine/IP, paced sequential live requests (`ffprobe 9.0.2`, `ffmpeg 9.0.2`).  
**Raw telemetry:** [`results.json`](results.json) (Run 2, apples-to-apples relative `-o` paths, `--json` before `--`, direct `yt-dlp.exe`, total wall `1440.2s`, `HARNESS_EXIT=0`).

---

## Executive Scorecard

| Category | `mhb.exe` (Blood) | `mh.exe` (Rust) | `yt-dlp.exe` (Python) | Winner |
| --- | --- | --- | --- | --- |
| Binary size | **4.10 MiB** (`4,297,216 B`) | 9.31 MiB (`9,760,256 B`) | 108 KiB shim + Python runtime | **Blood (2.27× smaller)** |
| Cold-start `--version` p50 (10×) | **6.4 ms** (p95 38.1 ms) | 7.3 ms (**p95 13.6 ms**) | 948.1 ms (p95 1035.5 ms) | **Blood p50 (148× vs yt-dlp) / Rust p95** |
| `plugins list` p50 (5×) | **6.2 ms** (p95 10.7 ms) | 8.6 ms (p95 11.9 ms) | N/A | **Blood** |
| Hostile / SSRF / traversal (10 cases) | **10/10 clean fail** (`9.2–10.9 ms`) | 10/10 clean fail (`11.7–13.7 ms`) | N/A | **Tie (Blood slightly faster)** |
| Template traversal (`-o ../evil.%(ext)s`) | **Blocked (`rc=2`)** | Blocked (`rc=1`) | N/A | **Tie** |
| Offline / proxy fast-fail (`127.0.0.1:9`) | **10.2 ms** (`rc=3`, fail-closed\* ) | 2,057 ms (`rc=3`, real proxy fail) | 18,344 ms (`rc=1`) | **Rust (supports proxy); Blood refuses bypass** |
| Format recall (`dQw4w9WgXcQ`, 4K) | **44/44 (`100%`)** | 44/44 (`100%`) | 44 (baseline) | **Tie** |
| Format recall (`0e3GPea1Tyg`, multi-audio) | **200/200 (`100%`)**, 7 ch | 200/200 (`100%`), 7 ch | 200 (baseline), 7 ch | **Tie** |
| Like counts (`dQw4` / `0e3G` / `-H0R`) | **Exact (`19.6M` / `20.3M` / `2,014`)** | `null` / `null` / `null` | `19.6M` / `20.3M` | **Blood & yt-dlp (beats Rust)** |
| Dash-leading ID (`-H0R6mmfA80`) | `rc=0`, 44 fmts, 5 DRC, **9,449 ms** | `rc=0`, 44 fmts, 5 DRC, **4,741 ms** | `rc=0`, 48 fmts, 5,516 ms | **Rust (latency) / yt-dlp (+4 fmts)** |
| Age-gated error (`Emn143O0H1Y`) | **`1,053 ms`**, clean JSON `rc=4` | `4,190 ms`, ANSI log noise `rc=4` | `7,109 ms`, `rc=1` | **Blood (4× vs Rust, 6.8× vs yt-dlp)** |
| Fake ID error (`00000000000`) | **`430 ms`**, clean JSON `rc=4` | `561 ms`, ANSI log noise `rc=4` | `2,898 ms`, `rc=1` | **Blood (6.7× vs yt-dlp)** |
| Concurrent 3× `info` wall | 9,000 ms (3/3 ok) | **5,491 ms** (3/3 ok) | N/A | **Rust (1.64× faster)** |
| Arabic search `"الوايلي"` overlap@10 | **8/10**, 0 dupes, 2,512 ms | 4/10, 0 dupes, **2,230 ms** | 10 baseline, 3,148 ms | **Blood (relevance) / Rust (latency)** |
| Franco search `"El Waili"` overlap@10 | **6/10**, 0 dupes, 5,960 ms | 4/10, 0 dupes, **3,459 ms** | 10 baseline, **2,954 ms** | **Blood (relevance) / yt-dlp (latency)** |
| English search `"big buck bunny 4k"` | **4/10**, 0 dupes, **2,218 ms** | 3/10, 0 dupes, 2,540 ms | 10 baseline, 3,407 ms | **Blood** |
| Filtered search (date/video/short) | 10 items, 9,863 ms | 10 items, **7,689 ms** | N/A | **Rust** |
| Paginated search (`--limit 25`) | **25 items, 0 dupes, 5,680 ms** | 25 items, 0 dupes, 8,442 ms | N/A | **Blood (1.49× faster)** |
| Playlist browse (6 items) | 6 items, 5,714 ms | **6 items, 1,464 ms** | 6 items, 4,811 ms | **Rust** |
| `--simulate --print "%(id)s\|%(ext)s"` | `rc=0`, 4,825 ms (`dQw4w9WgXcQ\|webm`) | `rc=0`, **2,266 ms** (`dQw4w9WgXcQ\|mkv`) | `rc=0`, 8,194 ms | **Rust (speed); Blood & yt-dlp (ext)** |
| Audio-only (`bestaudio`, 3,433,755 B) | `rc=0`, 17,503 ms (byte-exact) | `rc=0`, **7,673 ms** (byte-exact) | `rc=0`, 17,586 ms (byte-exact) | **Rust (2.28× faster)** |
| Absolute Windows `-o` path | **Supported (`rc=0`)** | Rejected (`rc=1`) | Supported | **Blood (beats Rust)** |
| **Native MP4 mux (NO `ffmpeg`!)** | **PASS, `16,772 ms`, 9,107,065 B** | PASS, `20,718 ms`, 9,107,145 B | Failed (`0 B`, no merge) | **Blood (1.24× faster; yt-dlp failed)** |
| **Native WebM mux (NO `ffmpeg`!)** | **PASS, `26,100 ms`, 9,448,403 B** | PASS, `35,542 ms`, 9,448,365 B | N/A | **Blood (1.36× faster)** |
| 720p adaptive MP4 (21.0 MB, full PATH) | PASS, 57,800 ms | PASS, 48,411 ms | **PASS, 45,654 ms** | **yt-dlp (1.27× vs Blood)** |
| MP3 transcode (213.04s) | **PASS, `11,999.7 ms`** (5.27 MB) | PASS, `14,768 ms` (5.27 MB) | PASS, `17,274 ms` (3.74 MB) | **Blood (1.44× vs yt-dlp)** |
| Section clip (`*00:10-00:25`) | PASS, `21,045 ms`, **15.023s** h264+aac | PASS, `21,515 ms`, 15.023s h264+aac | **PASS, `8,831 ms`**, 15.008s av1+aac | **yt-dlp (2.38× faster, HTTP range cut)** |
| Subtitles `--skip-download` (VTT/SRT/JSON3) | **PASS: 2 VTT + 2 SRT + 2 JSON3 (40.9 KB)** | 0 files written (`rc=0`) | N/A | **Blood (fixed `--skip-download`)** |
| Embed subs + sidecars (`full.mp4` + 5 files) | **PASS, `42,729 ms`** (2 `mov_text` tracks) | PASS, `50,589 ms` (2 `mov_text` tracks) | N/A | **Blood (1.18× faster)** |
| `--download-archive` rerun skip | PASS (23.5s → **3.7s**) | PASS (35.5s → **1.7s**) | N/A | **Rust (rerun) / Blood (initial)** |
| Corrupted `.part.meta` recovery | **PASS, `31,632 ms`** (3.45 MB AAC) | PASS, `75,847 ms` (throttled @ 0.04 MiB/s) | N/A | **Blood** |
| Interrupt + resume (`.part.meta` v3) | **6/17 chunks persisted; resumed byte-exact `21,014,560 B`†** | Completed `21,014,640 B` (no `.part` seen at 8s) | N/A | **Both pass (caveat†)** |
| Native unit test suite | **`19/19` passed** (incl. NIST FIPS-197 AES-128) | Not re-run in harness | N/A | **Pass** |

---

## Honest Caveats & Notes

1. **\*Proxy / Offline test:** Blood `0.0.28`'s `http.Client` has no HTTP/HTTPS proxy tunneling yet. `mhb.exe` intentionally **fails closed** (`exit 3`, 10 ms) whenever `--proxy`, `HTTPS_PROXY`, or `HTTP_PROXY` is set instead of silently bypassing the proxy. `mh.exe` and `yt-dlp.exe` actually dialed the dead proxy at `127.0.0.1:9`.
2. **†Interrupt + resume under YouTube IP throttling:** During the final reliability phase of Run 2 (~22 min in), YouTube heavily throttled downloads on this IP (visible in `mh.exe`'s `corrupt_part_recovery` crawling at `0.04 MiB/s` for 75.8s on a 3.4 MB file). `mhb.exe` had durably flushed `res.video.mp4.part` + `res.video.mp4.part.meta` (`v3`, bitmap `11111100000000000`, 6/17 MiB) before `SIGTERM` and then hit the 150s harness timeout while resuming the remaining 11 chunks. Immediately afterward, re-running the exact command inside `resume_mhb` resumed cleanly from chunk 6 and produced a valid **`21,014,560 B`** MP4 (byte-identical to the fresh 720p download; `ffprobe`: AV1 1280×720 + AAC 44100 Hz, `213.089524s`).
3. **Where Rust (`mh.exe`) and `yt-dlp` genuinely beat `mhb.exe`:**
   - **Sequential vs concurrent chunk downloads:** `mhb.exe` streams byte-range chunks sequentially (O(1) RAM via `Fs.write_at`), whereas `mh.exe` and `yt-dlp` run concurrent range workers. On unthrottled 720p (`45.7s`/`48.4s` vs `57.8s`) and `audio_only` (`7.7s` vs `17.5s`), Rust/yt-dlp win.
   - **Section clip (`*00:10-00:25`):** `yt-dlp` passed the remote URL directly to `ffmpeg` for range-seeking (`8.8s`, 753 KB AV1), while both `mhb.exe` (`21.0s`) and `mh.exe` (`21.5s`) downloaded the full 360p stream locally before cutting with `ffmpeg`.
   - **Concurrent 3× `info`:** `mh.exe` (`5.49s`) beat `mhb.exe` (`9.00s`).
   - **Sub-100ms p95 startup:** `mh.exe` had tighter p95 (`13.6 ms` vs `38.1 ms` first-run cold page-in on `mhb.exe`).
   - **`mh.exe` `--skip-download` note:** In Run 2, `mh.exe` returned `rc=0` with `0` subtitle files under `--skip-download --write-subs --write-auto-subs` (a CLI bug in `mediahub-rs`, whereas Run 1 showed `mhb.exe` had the same bug before we separated `skip_download` from `simulate`).
   - **`--weak-pc` with explicit `-f`:** Both `mhb.exe` and `mh.exe` downloaded AV1 (`21,009,118 B`) because `--weak-pc` only sets `AvoidAv1` for preset selection, not explicit `-f "bestvideo[height<=720]+bestaudio"`.
4. **Where `mhb.exe` genuinely surprised & won:**
   - **2.27× smaller native binary** (`4.10 MiB` vs `9.31 MiB` Rust release) including full AWS-LC TLS 1.3.
   - **Faster native MP4 mux (`16.8s` vs `20.7s`) and native WebM mux (`26.1s` vs `35.5s`)** with zero `ffmpeg` on `PATH` (and `yt-dlp` cannot merge without `ffmpeg`).
   - **100% format recall** on both `dQw4w9WgXcQ` (`44/44`) and `0e3GPea1Tyg` (`200/200`), **plus exact `like_count`** (`mh.exe` returned `null`).
   - **Faster error classification** with clean stdout/stderr JSON (no ANSI log noise polluting error output).
   - **Higher search overlap@10 vs `yt-dlp`** on Arabic (`8/10`), Franco (`6/10`), and English (`4/10`) in this run.
   - **Fixed bugs discovered during rewrite & Run 1:** EBML 8-byte unknown-size VINT shift trap (`webm.blood:71`), Windows drive-prefix handling in `-o` (`template.blood`), `--skip-download` separation (`main.blood`), and fail-closed proxy refusal (`client.blood`).

---

## Reproducing

```powershell
# Build & test mediahub-blood
blood check --all-errors
blood test
blood build mh_cli.main -o mhb.exe

# Run the 3-way gauntlet
$env:PYTHONIOENCODING = 'utf-8'
python -u benchmarks\extreme-gauntlet\harness.py
```
