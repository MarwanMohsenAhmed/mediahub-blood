# mediahub-blood

A clean-room, code-by-code rewrite of [`mediahub-rs`](https://github.com/MarwanMohsenAhmed/mediahub-rs) in the [**Blood**](https://github.com/anomalyco/blood) programming language (`blood 0.0.28`, AWS-LC TLS 1.3), benchmarked head-to-head against both `mediahub-rs` (Rust `1.100.1`) and `yt-dlp`.

> **Result headline:** `mhb.exe` is **4.10 MiB** (**2.27× smaller** than Rust release `mh.exe` at 9.31 MiB), starts in **6.4 ms p50** (**148× faster** than `yt-dlp` at 948 ms), achieves **100% format recall** vs `yt-dlp` (`44/44` on 4K `dQw4w9WgXcQ`, `200/200` on multi-audio `0e3GPea1Tyg`), passes **native MP4 (AV1+AAC) and WebM (VP9+Opus) muxing with zero `ffmpeg` on `PATH`**, extracts **likes + chapters + 161–173 subtitles**, and passes **19/19** native Blood unit tests.

## Architecture (10 Blood Packages)

See [`DEEP_ANALYSIS.md`](DEEP_ANALYSIS.md) for the complete architecture analysis of `mediahub-rs` and the 13 subtle bugs discovered and fixed during the rewrite.

| Package | Path | Responsibility |
| --- | --- | --- |
| `mh_types` | `crates/mh_types/` | Core domain types (`MediaItem`, `MediaFormat`, `SubtitleTrack`, `Chapter`, `PluginError`, `HostServices` effect) |
| `mh_cache` | `crates/mh_cache/` | Pure-Blood SHA-256 + atomic TTL disk cache |
| `mh_core` | `crates/mh_core/` | URL normalization/redaction, RFC 8216 HLS M3U8 parser, format selector & `yt-dlp`-compatible expression/sort engine (`!^=`, `!$=`, `!*=`, `!~=`) |
| `mh_net` | `crates/mh_net/` | Netscape cookie jar (`HttpOnly`, expiry, `Secure`), lexical SSRF/redirect/loopback guard, `Retry-After` cap, fail-closed proxy refusal, `http.Client` adapter |
| `mh_mux` | `crates/mh_mux/` | Pure-Blood zero-`ffmpeg` MP4 (ISOBMFF) and WebM (EBML/Matroska) copy-muxers |
| `mh_dl` | `crates/mh_dl/` | O(1)-RAM positional streaming chunk writer (`Fs.open`/`write_at`/`sync(.Ordered)`/`rename`), `.part.meta` v3 resume, pure-Blood FIPS-197 AES-128-CBC + PKCS#7 HLS decryption, JSON3/VTT/SRT subtitles, `ffmpeg` fallback |
| `mh_plugin_youtube` | `plugins/mh_plugin_youtube/` | InnerTube extractor (`VISIONOS`/`ANDROID_VR`/`WEB`/`TV` matrix), `next` metadata (likes + chapters), multilingual search + filters + pagination, playlist/channel browse, PO-token hook |
| `mh_cli` | `apps/mh_cli/` | Full CLI (`info`, `formats`, `search`, `browse`, `download`, `plugins list`), dash-leading ID support, Windows/POSIX `-o` templates, `--skip-download`, `--download-archive`, sidecars, embeds, AWS-LC TLS 1.3 |
| `mh_tui` | `apps/mh_tui/` | Interactive TUI (`mhb-tui.exe`, **4.64 MiB** vs `9.60 MiB` Rust `mh-tui.exe`) on Blood's `tui` + `terminal` pure-Blood Win32 Console backend: 5 pill tabs (`Search/URL`, `Info`, `SQ`, `Queue`, `Settings`), splash intro, background worker + `WakeChannel`, pure-Blood Arabic glyph shaping & BiDi reordering (incl. Lam-Alef ligatures), keyboard + mouse navigation |
| `mh_launcher` | `apps/mh_launcher/` | Launch manifest validation + minimal stub binary (`120.5 KiB`) |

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
.\mhb.exe download dQw4w9WgXcQ -f "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]" --merge-format mp4 -o "%(title)s.%(ext)s"
.\mhb.exe download dQw4w9WgXcQ --skip-download --write-subs --write-auto-subs --sub-langs en --sub-format vtt
.\mhb-tui.exe
.\mhb-tui.exe --no-intro "الوايلي"
```

## 3-Way Extreme Gauntlet Results

Full methodology, raw JSON (`benchmarks/extreme-gauntlet/results.json`), and honest win/tie/loss breakdown live in [`benchmarks/extreme-gauntlet/REPORT.md`](benchmarks/extreme-gauntlet/REPORT.md).

## Bugs Found in `mediahub-rs` & Fixed in Blood

Highlights (all 13 documented in [`DEEP_ANALYSIS.md`](DEEP_ANALYSIS.md)):
- Single-stream HTTP `410` URL refresh, resumed `speed_bps` inflation, `PartMeta::serialize` `resume_key` trim mismatch, `download_sidecar` atomic cleanup.
- WebM `Cluster` block/Timecode ordering and `SeekHead` 95-byte edge omission (expanded to 128 B reserve).
- MP4 `stsd` encryption scan false-positives.
- Subtitle cue-less `"WEBVTT\n\n"` acceptance.
- Archive writer hardcoded `"youtube"` instead of `item.plugin_id`.
- Windows absolute `-o` paths supported cleanly when drive prefix is literal (while still rejecting `..` and `:` inside rendered template variables).
- `like_count` extracted on videos where `mh.exe` returned `null`.

## Intentional Deferrals & Honest Limitations

- **HTTP/HTTPS proxy tunneling:** Blood `0.0.28`'s `http.Client` has no proxy transport yet; `mhb.exe` fails closed (`exit 3`) whenever `--proxy`, `HTTPS_PROXY`, or `HTTP_PROXY` is set instead of bypassing the proxy.
- **Sequential chunk downloads:** Direct downloads stream chunks sequentially (O(1) RAM via `write_at`), unlike `mediahub-rs`'s multi-worker concurrent range downloader — visible on unthrottled large 720p+ files.
- **Browser cookie extraction (`cookies_browser.rs`):** Firefox SQLite / Chromium Windows DPAPI `v10`/`v20` decryption is not yet ported (Netscape `cookies.txt` via `--cookies` is supported).
- **Self-updater (`update` subcommand):** Not yet ported (external `clients_matrix.json` via `--clients-file` or cache is supported).
- **TUI thumbnails / HD Sixel:** `mhb-tui` implements all 5 tabs, splash intro, Arabic shaping/BiDi, SQ batch queue, live background YouTube worker, keyboard/mouse navigation, and `--ascii` mode, while HD Sixel thumbnail rendering is not yet ported.
- **JS signature decipher (QuickJS):** Not ported; relies on modern InnerTube clients (`VISIONOS`, etc.) that return direct URLs.
- **`mh_launcher`:** Currently provides manifest validation and a stub `main()` (TOML scan/list/launch wiring not yet completed).
- **`--weak-pc` with explicit `-f`:** Like `mediahub-rs`, `--weak-pc` only biases codec preference for preset selection (`AvoidAv1`), not explicit `-f` expressions.

## License

MIT — see [`LICENSE`](LICENSE).
