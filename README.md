# mediahub-blood

A clean-room, code-by-code rewrite of [`mediahub-rs`](https://github.com/MarwanMohsenAhmed/mediahub-rs) in the [**Blood**](https://github.com/anomalyco/blood) programming language (`blood 0.0.28`, AWS-LC TLS 1.3), benchmarked head-to-head against both `mediahub-rs` (Rust `1.100.1`) and `yt-dlp`.

> **Build status:** All 10 Blood packages pass `blood check --all-errors` and **26/26** native Blood unit tests (including `mh_mux`, non-canonical IPv4/IPv6 SSRF, `kbps` selector filters, AES-128-CBC + PKCS#7, subtitle HTML/surrogate guards, and `mh_tui`). See [`benchmarks/extreme-gauntlet/REPORT.md`](benchmarks/extreme-gauntlet/REPORT.md) for the randomized `N=5` 3-way benchmark results vs `mediahub-rs` and `yt-dlp`.

## Architecture (10 Blood Packages)

See [`DEEP_ANALYSIS.md`](DEEP_ANALYSIS.md) for the architecture analysis of `mediahub-rs` and the subtle bugs addressed during the rewrite and hardening pass.

| Package | Path | Responsibility |
| --- | --- | --- |
| `mh_types` | `crates/mh_types/` | Pure (`caps: []`) domain types (`MediaItem`, `MediaFormat`, `SubtitleTrack`, `Chapter`, `PluginError`, `shareable HostServices` service) |
| `mh_cache` | `crates/mh_cache/` | Pure-Blood FIPS 180-4 SHA-256 + atomic TTL disk cache (16-byte header-only expiry scan via `Fs.read_exact_at`) |
| `mh_core` | `crates/mh_core/` | Pure (`caps: []`) URL normalization/redaction, RFC 8216 HLS M3U8 parser, format selector & `yt-dlp`-compatible expression/sort engine (`kbps` bitrate filters, `!^=`, `!$=`, `!*=`, `!~=`) |
| `mh_net` | `crates/mh_net/` | Netscape cookie jar (`HttpOnly`, expiry, `Secure`), canonical + non-canonical IPv4/IPv6 SSRF/redirect/loopback guard (incl. octal/hex/int/shorthand IPv4, `::ffff:a9fe:a9fe`, `168.63.129.16`, TEST-NET), cross-origin redirect header stripping (`Cookie`, `Authorization`, `Proxy-Authorization`, `X-Goog-AuthUser`, `X-YouTube-Identity-Token`), `Retry-After` cap, fail-closed proxy refusal (`HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY`, redacted credentials) |
| `mh_mux` | `crates/mh_mux/` | Pure-Blood zero-`ffmpeg` MP4/fMP4 (ISOBMFF, v1 64-bit durations, type/version-aware `stsd` encryption check) and WebM (EBML/Matroska, uncapped top-level `Segment`) copy-muxers |
| `mh_dl` | `crates/mh_dl/` | O(1)-RAM positional streaming direct & HLS VOD/live writers (`Fs.open`/`write_at`/`sync(.Ordered)`/`rename`), `.part.meta` v3 resume, strict HTTP 206 `Content-Range` requirement, pure-Blood FIPS-197 AES-128-CBC + PKCS#7 HLS decryption, hardened JSON3/VTT/SRT subtitles, `Fs.rename` mux finalization + `ffmpeg` fallback (with chapter shifting & subtitle mapping) |
| `mh_plugin_youtube` | `plugins/mh_plugin_youtube/` | InnerTube extractor (`VISIONOS`/`IOS_PRODUCER`/`TVHTML5`/`WEB` matrix), `next` metadata (likes + chapters with updated `visitor_data`), deduplicated secondary probe, PO-token re-bootstrap with triggering-client retry, multilingual search + filters + pagination |
| `mh_cli` | `apps/mh_cli/` | Full CLI (`info`, `formats`, `search`, `browse`, `download`, `plugins list`), dash-leading ID support, sanitized Windows/POSIX `-o` templates, `--skip-download` with sidecars/subs, `--weak-pc` + `-f` AV1 avoidance, per-track `--embed-subs` lang tagging, paginated playlist downloads, `--json` error handling on parse failures, `--download-archive`, AWS-LC TLS 1.3 |
| `mh_tui` | `apps/mh_tui/` | Interactive TUI (`mhb-tui.exe`) on Blood's `tui` + `terminal` pure-Blood Win32 Console backend: 5 pill tabs (`Search/URL`, `Info`, `SQ`, `Queue`, `Settings`), splash intro, background worker + `WakeChannel`, pure-Blood Arabic glyph shaping & BiDi reordering (incl. Lam-Alef ligatures), keyboard + mouse navigation |
| `mh_launcher` | `apps/mh_launcher/` | Launch manifest validation + minimal stub binary |

## Build & Test

Requires [Blood](https://github.com/anomalyco/blood) `0.0.28` (`clang` + `lld-link` on Windows for `tls.awslc` FFI).

```powershell
blood check --all-errors
blood test
blood build mh_cli.main -o mhb.exe
blood build mh_tui.main -o mhb-tui.exe
blood build mh_launcher.main -o mhb-launcher.exe
```

## Quick Usage

```powershell
.\mhb.exe --version
.\mhb.exe plugins list
.\mhb.exe info dQw4w9WgXcQ --json
.\mhb.exe info --json -- -H0R6mmfA80
.\mhb.exe search "الوايلي" --limit 10 --json
.\mhb.exe browse "https://www.youtube.com/playlist?list=PLXIclLvfETS0GFbNbRpwCgh1CGwO6hLrv" --limit 10 --json
.\mhb.exe download dQw4w9WgXcQ --client-matrix .\clients_matrix.json -f "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]" --merge-format mp4 -o "%(title)s.%(ext)s"
.\mhb.exe download dQw4w9WgXcQ --skip-download --write-subs --write-auto-subs --sub-langs en --sub-format vtt
.\mhb-tui.exe
.\mhb-tui.exe --no-intro "الوايلي"
```

## 3-Way Benchmark Results

Full methodology, raw JSON (`benchmarks/extreme-gauntlet/results_v3.json`), and win/tie/loss breakdown live in [`benchmarks/extreme-gauntlet/REPORT.md`](benchmarks/extreme-gauntlet/REPORT.md).

## Intentional Deferrals & Honest Limitations

- **HTTP/HTTPS/SOCKS proxy tunneling:** Blood `0.0.28`'s `http.Client` has no proxy transport yet; `mhb.exe` and `mhb-tui.exe` fail closed (`exit 3`) whenever `--proxy`, `HTTPS_PROXY`, `HTTP_PROXY`, or `ALL_PROXY` is set (unless `NO_PROXY=*`), redacting proxy credentials from errors.
- **Sequential direct chunk downloads:** Direct downloads stream chunks sequentially (O(1) RAM via `write_at`), unlike `mediahub-rs`'s multi-worker concurrent AIMD range downloader — visible on unthrottled large files.
- **No HLS segment-level resume across crashes yet:** HLS VOD/live downloads now stream straight to `.part` in O(1) RAM with `sync(.Ordered)`, pick the highest-bandwidth variant, honor `rate_limit_bps`, and propagate HTTP 403/410 on live polling, but crash-resume of individual completed VOD segments (`.part.hls_frags`) is still Rust-only.
- **Native muxer RAM & MP4 layout limits:** `mh_mux` lifts the WebM 256 MiB `Segment` cap and writes v1 64-bit MP4 durations when `> u32::MAX`, but still buffers input/output tracks in RAM (unlike `mediahub-rs`'s 256 KiB streaming copy), writes non-interleaved MP4 chunks, and omits `edts`/`elst` + `tfdt` preservation.
- **Browser cookie extraction (`cookies_browser.rs`):** Firefox SQLite / Chromium Windows DPAPI `v10`/`v20` decryption is not yet ported (Netscape `cookies.txt` via `--cookies` is supported).
- **Self-updater (`update` subcommand):** Not yet ported (external `clients_matrix.json` via `--client-matrix` or cache is supported).
- **TUI thumbnails / HD Sixel:** `mhb-tui` implements all 5 tabs, splash intro, Arabic shaping/BiDi, SQ batch queue, live background YouTube worker, keyboard/mouse navigation, and `--ascii` mode, while HD Sixel thumbnail rendering is not yet ported.
- **JS signature decipher (QuickJS):** Not ported; relies on JS-less InnerTube clients (`VISIONOS`, `IOS_PRODUCER`, `TVHTML5`, `WEB`) that return direct URLs.
- **Sequential `/next` metadata fetch:** `/next` (likes/chapters) currently runs after `/player` rather than concurrently.
- **`-f all` & `-S hdr`/`quality`:** `-f all` warns and downloads only the first match; `hdr` and `quality` sort keys are not yet implemented.
- **`mh_launcher`:** Currently provides manifest validation and a stub `main()` (TOML scan/list/launch wiring not yet completed).
- **Single-site scope:** YouTube only.

## License

MIT — see [`LICENSE`](LICENSE).
