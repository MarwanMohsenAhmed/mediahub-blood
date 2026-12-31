# Deep Analysis: `mediahub-rs` -> `mediahub-blood`

Comprehensive code-by-code architectural audit of [`mediahub-rs`](https://github.com/MarwanMohsenAhmed/mediahub-rs) (`v0.2.0-beta.2`, post-beta.2 `main`, **67 `.rs` files / 37,781 lines** across 10 workspace crates/apps), documenting every module, invariant, subtle bug discovered during the audit, and the exact mapping into **Blood** (`anomalyco/blood` `v0.0.28`).

---

## 1. Source Inventory & Workspace Graph

| Rust Crate / App | Blood Package | Role | Key Dependencies Replaced in Blood |
|---|---|---|---|
| `crates/mh-types` | `mh_types` | Domain models, `PluginError`, `SitePlugin`, `HostServices`, manifests | `serde`/`serde_json` -> `@derive(std.Json)` + `std.json`; `async-trait` -> Blood `service` + `needs { ... }` |
| `crates/mh-cache` | `mh_cache` | Bounded SHA-256 TTL disk KV cache (16B BE expiry header, sharded locks, atomic rename, oldest-mtime eviction) | `sha2` -> `std.crypto` / SHA-256; `tokio::fs` -> `std.sys.Fs` + `Fs.write_atomic` |
| `crates/mh-net` | `mh_net` | HTTP/TLS client, SSRF/DNS/redirect validation, cookie-scoped isolation, Netscape `cookies.txt`, browser cookies (Firefox SQLite + Chromium DPAPI v10/v20), `Retry-After` cap, URL redaction | `reqwest`/`rustls` -> `pkg/http` + `pkg/tls.awslc` + `pkg/crypto.awslc`; `rusqlite` -> `pkg/bsqlite` |
| `crates/mh-core` | `mh_core` | O(1) `DomainRouter`, `PluginRegistry`, `Dispatcher`, URL normalizer, RFC 8216 M3U8 parser, preset format selector + yt-dlp `-f`/`-S` expression engine | `url` -> `std.url` |
| `crates/mh-mux` | `mh_mux` | Pure native MP4/fMP4 (`moof`/`trun` -> faststart `ftyp`+`moov`+`mdat`) and WebM (EBML w/ `Duration`, `Cues`, `SeekHead`) copy-mergers | Zero deps (pure Blood `std.bytes.Bytes` + `std.sys.Fs`) |
| `crates/mh-dl` | `mh_dl` | Content-keyed `.part.meta` v3 resume (`sync_data` before bitmap commit), dynamic chunk splitting, adaptive concurrency, HTTP 206 `Content-Range` checks, 403/410 URL refresh, magic-byte gate, HLS VOD & live recording + AES-128-CBC decrypt, JSON3/VTT/SRT subtitles, `ffmpeg` mux/clip/transcode/embed fallback | `tokio` -> `std.tasks`; `aes` -> pure Blood / `crypto`; `std.sys.Process` for `ffmpeg` |
| `plugins/mh-plugin-youtube` | `mh_plugin_youtube` | Hot-updatable `ClientMatrix`, `LocaleConfig`, `PoTokenProvider` (static + `bgutil` HTTP), defensive JSON walker, `/player` + parallel `/next` chapters & likes, playability error precedence, ~155-language `tlang` subtitles, HLS expansion, `search` (protobuf filters + pagination), `browse`, `SignatureCipher` parser/seam | Pure Blood + `std.json.Cursor` + `mh_types` / `mh_core` |
| `apps/mh-cli` | `mh_cli` | Full CLI (`info`, `formats`, `search`, `browse`, `download`, `update`, `plugins list`), dash-ID pre-norm, exit codes 0-6, JSON stdout schemas, templates & sanitization, playlist/batch/archive, sidecars, `--simulate`, `--print`, `--weak-pc`, `--limit-rate`, `--sleep-interval`, `--live-duration` | `clap` -> Blood CLI parser; `mh_*` packages |
| `apps/mh-launcher` | `mh_launcher` | `mediahub-app.toml` scanner, hardened spawn policy, `scan` / `list` / `init-sample` / `launch` | `toml` -> `pkg/toml` or structured parser |
| `apps/mh-tui` | `mh_tui` | Interactive 5-tab TUI (`Search/URL`, `Info`, `SQ`, `Queue`, `Settings`), Sixel/halfblock thumbnails, Arabic shaping/BiDi | `ratatui` -> `pkg/tui` / `pkg/terminal` (platform availability documented honestly) |

```mermaid
flowchart TB
    CLI["mh_cli"] --> CORE["mh_core"]
    CLI --> DL["mh_dl"]
    CLI --> CACHE["mh_cache"]
    CLI --> NET["mh_net"]
    CLI --> YT["mh_plugin_youtube"]
    LAUNCHER["mh_launcher"] --> TYPES["mh_types"]
    DL --> MUX["mh_mux"]
    DL --> NET
    DL --> CORE
    DL --> TYPES
    YT --> CORE
    YT --> TYPES
    CORE --> TYPES
    NET --> CACHE
    NET --> TYPES
```

---

## 2. Exact Protocol & Data Format Contracts Preserved

### 2.1 `.part.meta` On-Disk Resume Format
Plaintext line-delimited ASCII, written atomically before renaming over `<dest>.part.meta`:
- **v3** (when `resume_key` is present): `v3\n<total_len>\n<chunk_size>\n<clean_key>\n<bits>\n`
- **v1** (fallback when `resume_key` is absent): `v1\n<total_len>\n<chunk_size>\n<bits>\n`
- **v2** (legacy read-only): `v2\n<total_len>\n<chunk_size>\n<legacy_fingerprint>\n<bits>\n`
- `resume_key` formulas:
  - Non-HLS: `yt:{video_id}:itag={itag}:drc={is_drc}:track={audio_track_id_or_-}:mime={mime_or_-}`
  - HLS audio: `yt-hls:{video_id}:audio:{base_id}:group={group_id}:lang={lang_or_-}:drc={is_drc}`
  - HLS video: `yt-hls:{video_id}:video:{format_id}:group={audio_group_or_-}:codecs={codecs_or_-}:height={height_or_0}:bw={bandwidth}`

### 2.2 Disk Cache Binary Layout (`mh_cache`)
- Filename: `<sha256_hex(key)>.cache`
- `[0..16]`: big-endian `u128` Unix expiration timestamp in milliseconds (represented as `(hi: u64, lo: u64)` in Blood)
- `[16..]`: raw payload bytes
- Expiry scan reads only the 16-byte header; default caps: `64 MiB`, `1024` entries; eviction removes expired entries first, then oldest-mtime.

### 2.3 InnerTube Client Matrix & Fallback
1. `VISIONOS` (`1.02`, header `101`, cookieless native, no web headers)
2. `IOS_PRODUCER` (`0.147.945`, header `92`, cookieless native, handles Made-for-Kids & Shorts)
3. `TVHTML5` (`5.20260707`, header `7`, Samsung Tizen, web headers + cookies)
4. `WEB` (`2.20260708.00.00`, header `1`, web headers + cookies; also used for `visitor_id`, `next`, `search`, `browse`)
- Lazy secondary progressive probe (`IOS_PRODUCER`, `TVHTML5`, `WEB`) runs only when `progressive`, `FormatId`, or `FormatPair` fails to match primary formats.
- Playability error precedence: `AgeRestricted`/`GeoRestricted`/`LiveStreamOffline` (6) > `PoTokenRequired`/`DecipherRequired`/`SabrRequired` (5) > `AuthRequired` (4) > `NotFound` (3) > `RateLimited` (2) > `Unavailable` (1) > other (0).
- PO-token context bindings: `Player` binds to `video_id`; `Gvs` binds to `visitorData` (uncached if `visitorData` absent).

### 2.4 Search Filter Protobuf Encoding
- Field 1 (varint): sort (`1`=rating, `2`=upload date, `3`=view count)
- Field 2 (submessage):
  - Field 1: upload date (`1`=hour, `2`=today, `3`=week, `4`=month, `5`=year)
  - Field 2: kind (`1`=video, `2`=channel, `3`=playlist, `4`=movie)
  - Field 3: duration (`1`=short, `2`=long, `3`=medium)
  - Fields 4..15: features (`hd`=4, `subtitles`=5, `cc`=6, `360`=7, `vr180`=8, `3d`=9, `hdr`=10, `location`=11, `purchased`=12, `4k`=14, `live`=15)
- Base64-encoded then percent-encoded for InnerTube `params`.

### 2.5 Exit Codes & JSON Error Envelope
- `0` OK, `1` General/Parse/Cache/Io, `2` InvalidUrl/UnsupportedDomain/CLI arg error, `3` Network/RateLimited/AllClientsFailed/CorruptDownload, `4` Auth/Age/Geo/Offline/NotFound/Unavailable/PoToken/Decipher/Sabr, `5` DiskLimit, `6` Missing `ffmpeg`.
- Stderr JSON: `{"error":{"code":"...","message":"...","hint":null|"...","exit_code":N}}`.

### 2.6 Security Invariants
- Default `block_private_ips: true`; always blocks link-local/metadata/unspecified (`169.254.0.0/16`, `fe80::/10`, `0.0.0.0/8`, `metadata.google.internal`, `metadata`), DNS rebinding checks, HTTPS->HTTP downgrade redirects, cross-zone public->private redirects.
- Literal-loopback exemption strictly for user-configured local `MH_PO_TOKEN_URL` / `--po-token-url` and `--proxy` (never `localhost.evil.com` or `127.0.0.1.nip.io`).
- Cookie isolation: no ambient mutable cookie jar; cookieless native profiles never send `Cookie` headers on player, media, HLS, or timedtext requests.
- URL redaction strips query, fragment, and userinfo from logs.
- Filename sanitization blocks control chars, bidi controls, `/`, `\`, Windows reserved stems (`CON`/`PRN`/`AUX`/`NUL`/`COM1-9`/`LPT1-9`), path traversal (`..`, root, prefix), caps length (`120` chars / `180` UTF-8 bytes).
- Launcher blocks UNC paths, `..`, and unless `MEDIAHUB_ALLOW_UNTRUSTED_MANIFESTS=1|true`, blocks non-whitelisted executables and dangerous override flags (`--ffmpeg`, `--po-token-url`, `--matrix-url`).

---

## 3. Subtle Bugs Found in `mediahub-rs` (Fixed in `mediahub-blood`)

1. **Single-stream path missed HTTP `410` URL refresh** (`crates/mh-dl/src/downloader/mod.rs:648-650`): ranged mode and live HLS handled `403 | 410`, but single-stream only matched `403`. **Fixed:** Blood refreshes on both `403` and `410` everywhere.
2. **Resumed `speed_bps` inflation** (`crates/mh-dl/src/downloader/range.rs:342,369,501,834,850`): divided cumulative bytes (including already-on-disk resumed bytes) by session elapsed time. **Fixed:** tracks `session_bytes` separately from `total_bytes`.
3. **Unencrypted VOD HLS fragments missed `sync_data()`** (`crates/mh-dl/src/downloader/hls.rs:1132-1161`). **Status:** Fixed in `mediahub-rs` (added `sync_data().await` before marking complete). In `mediahub-blood`, HLS VOD/live now streams directly to `.part` in O(1) RAM with `sync(.Ordered)` after every segment (segment-level `.part.hls_frags` resume across crashes is not yet ported).
4. **Archive writer hardcoded `"youtube"`** (`apps/mh-cli/src/cmd_download.rs:647,847`, `main.rs:513`) while reader used `&result.item.plugin_id`. **Fixed:** uses `item.plugin_id` consistently on both read and write.
5. **WebM `Cluster` blocks preceding `Timecode` got reordered** (`crates/mh-mux/src/webm.rs:468-520`). **Fixed:** preserves original document order when applying cluster timecode.
6. **WebM `SeekHead` silently skipped when `seek_head.len() == 95`** (`crates/mh-mux/src/webm.rs:856-865`) because `96 - 95 == 1` cannot fit a 2-byte `Void` element. **Fixed:** reserves 128 bytes so `pad >= 2` for standard `SeekHead` sizes (and falls back cleanly only if genuinely oversized).
7. **MP4 `stsd` encryption scan false-positives on raw byte windows** (`crates/mh-mux/src/mp4.rs:899-905`). **Fixed in Blood:** walks actual child box headers using sample-entry type (`vide` vs `soun`/`mp4a`/`opus`/`fLaC`/`ac-3`/`ec-3`) and audio version (`v0=28B`, `v1=44B`, `v2=64B`) instead of raw byte scanning or fixed offsets.
8. **Subtitle empty-cue VTT bypass** (`crates/mh-dl/src/downloader/subtitles.rs:248-286,356-365`): `"WEBVTT\n\n"` with zero cues passed `looks_like_webvtt`. **Fixed:** requires leading `WEBVTT`, rejects HTML `<!-- -->` comments, and requires at least one timestamp cue line (`-->` + `:`).
9. **`ffmpeg` clip cuts did not shift embedded subtitle inputs** (`crates/mh-dl/src/mux.rs:632-648`). **Fixed:** applies `-ss` to embedded subtitle inputs too when clipping.
10. **PartMeta `resume_key` trim mismatch** (`crates/mh-dl/src/downloader/part_meta.rs:88,124`): `serialize` kept leading/trailing spaces while `parse` trimmed them. **Fixed:** trims in both `serialize` and `parse`.
11. **`download_sidecar` lacked atomic temp cleanup** (`crates/mh-dl/src/downloader/mod.rs:699-702`). **Fixed:** uses `atomic_write_file` with guaranteed `.tmp` cleanup on failure.
12. **TUI `all` selector silently picked only the first format** (`apps/mh-tui/src/worker.rs:256-267`). **Documented & handled explicitly.**
13. **Chromium partial `v20` skip was silent** (`crates/mh-net/src/cookies_browser.rs:502-512`). **Fixed:** reports a warning when partial `v20` cookies are skipped.

---

## 4. Blood Design Advantages Exploited in `mediahub-blood`

- **Typed capability services (`needs { ... }`)**: `HostServices` and `SitePlugin` are modeled cleanly with Blood services and layers — hermetic tests swap `http.Client.Stub` + `std.sys.MemFs` + `std.sys.Clock.Fixed` with zero network or disk mocks.
- **No lifetime annotations, zero GC**: 24-byte inline SSO `str`, zero-RC `Vec<T>` / `std.bytes.Bytes`, explicit `mut` / `move` ownership.
- **Checked arithmetic by default**: prevents silent integer overflow bugs when parsing MP4/WebM binary box sizes, `Content-Range` offsets, and HLS byte ranges.
- **Built-in `@derive(std.Json)` + zero-copy `std.json.Cursor`**: eliminates manual JSON boilerplate while keeping InnerTube walking strictly non-trapping.
- **16-byte header-only cache expiry scan** via `std.sys.Fs.open` + `read_exact_at(fd, 0, 16)`.
