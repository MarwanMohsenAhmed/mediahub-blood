#!/usr/bin/env python3
"""
Clean, Randomized, N=5 3-Way Technical Benchmark (v3):
  mhb.exe (mediahub-blood, Blood 0.0.28)
  vs mh.exe (mediahub-rs, Rust 1.100.1)
  vs yt-dlp (Python 3.14)

Improvements over v2 (harness.py):
  - Randomized/interleaved contender execution order per trial (eliminates IP-throttle bias)
  - N=5 trials for info, search, browse, audio_only (reports median p50, p95, min, max)
  - Separates true cold-start (run 1) from warm p50/p95 for --version
  - Filters sb* storyboard formats uniformly for yt-dlp across ALL videos (incl. VID_DASH)
  - Tests --embed-chapters on 0e3GPea1Tyg (which actually has chapters!)
  - Tests --weak-pc + -f (asserts AV1 is avoided)
  - Tests --skip-download --write-subs on both mhb and mh
  - Tests non-canonical IPv6 / octal / hex / integer / shorthand IPv4 SSRF & ALL_PROXY fail-closed
  - Strictly reports interrupt_resume harness outcome (never manually overridden)
  - Separates local ffmpeg remux baseline on identical downloaded streams
  - Deletes WORK_DIR automatically on completion (unless --keep-work is passed)
"""
from __future__ import annotations

import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
MHB = str(REPO_ROOT / "mhb.exe")
MH = r"c:\Users\Mark\Desktop\mediahub-rs\target\release\mh.exe"
YT_DLP = r"C:\Users\Mark\AppData\Local\Python\pythoncore-3.14-64\Scripts\yt-dlp.exe"
if not Path(YT_DLP).exists():
    YT_DLP = shutil.which("yt-dlp") or r"C:\nvm4w\nodejs\yt-dlp.cmd"
FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
FFPROBE = shutil.which("ffprobe") or "ffprobe"
MINIMAL_PATH = r"C:\Windows\System32"

OUT_DIR = Path(__file__).resolve().parent
WORK_DIR = Path(tempfile.gettempdir()) / "mh-extreme-gauntlet-v3"

VID_MAIN = "dQw4w9WgXcQ"
VID_DASH = "-H0R6mmfA80"
VID_MULTI = "0e3GPea1Tyg"
VID_FAKE = "00000000000"
PLAYLIST_URL = "https://www.youtube.com/playlist?list=PLXIclLvfETS0GFbNbRpwCgh1CGwO6hLrv"

RNG = random.Random(20261231)
N_TRIALS = 5


def run_cmd(
    args: list[str],
    *,
    timeout: int = 90,
    env: dict[str, str] | None = None,
    cwd: str | None = None,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
            cwd=cwd,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return {
            "rc": proc.returncode,
            "elapsed_ms": round(elapsed_ms, 1),
            "stdout": proc.stdout,
            "stderr": proc.stderr,
            "timed_out": False,
        }
    except subprocess.TimeoutExpired as exc:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return {
            "rc": -1,
            "elapsed_ms": round(elapsed_ms, 1),
            "stdout": (exc.stdout or "") if isinstance(exc.stdout, str) else "",
            "stderr": (exc.stderr or "") if isinstance(exc.stderr, str) else "",
            "timed_out": True,
        }


def percentile(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round((p / 100.0) * (len(s) - 1)))))
    return round(s[idx], 1)


def stats(vals: list[float]) -> dict[str, float]:
    if not vals:
        return {"p50_ms": 0.0, "p95_ms": 0.0, "min_ms": 0.0, "max_ms": 0.0}
    return {
        "p50_ms": percentile(vals, 50),
        "p95_ms": percentile(vals, 95),
        "min_ms": round(min(vals), 1),
        "max_ms": round(max(vals), 1),
    }


def parse_json_clean(stdout: str) -> tuple[Any | None, bool]:
    s = stdout.strip()
    if not s:
        return None, False
    try:
        return json.loads(s), True
    except json.JSONDecodeError:
        return None, False


def ffprobe_info(path: Path | None) -> dict[str, Any] | None:
    if not path or not path.exists() or path.stat().st_size == 0:
        return None
    r = run_cmd(
        [
            FFPROBE, "-v", "error",
            "-show_entries", "format=format_name,duration,size:stream=index,codec_type,codec_name,width,height:chapter=start_time,end_time",
            "-of", "json", str(path),
        ],
        timeout=20,
    )
    if r["rc"] != 0:
        return {"error": r["stderr"].strip()}
    try:
        return json.loads(r["stdout"])
    except json.JSONDecodeError:
        return {"error": "invalid ffprobe json"}


def check_media(r: dict[str, Any], out_file: Path | None) -> dict[str, Any]:
    info = ffprobe_info(out_file)
    streams = (info or {}).get("streams", []) if isinstance(info, dict) else []
    fmt = (info or {}).get("format", {}) if isinstance(info, dict) else {}
    return {
        "rc": r["rc"],
        "elapsed_ms": r["elapsed_ms"],
        "timed_out": r["timed_out"],
        "file_bytes": out_file.stat().st_size if out_file and out_file.exists() else 0,
        "format_name": fmt.get("format_name"),
        "duration_s": round(float(fmt["duration"]), 2) if fmt.get("duration") else None,
        "codecs": [f"{s.get('codec_type')}:{s.get('codec_name')}" for s in streams],
        "chapters_embedded": len((info or {}).get("chapters", []) or []) if isinstance(info, dict) else 0,
        "probe_error": (info or {}).get("error") if isinstance(info, dict) else None,
        "stderr": r["stderr"].strip()[:200],
    }


def first_media_file(d: Path, exts: tuple[str, ...]) -> Path | None:
    files = [p for p in d.iterdir() if p.is_file() and p.suffix.lower() in exts and not p.name.endswith(".part")]
    return max(files, key=lambda p: p.stat().st_size) if files else None


def clean_dir(name: str) -> Path:
    d = WORK_DIR / name
    if d.exists():
        shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True, exist_ok=True)
    return d


def no_ffmpeg_env() -> dict[str, str]:
    env = os.environ.copy()
    env["PATH"] = MINIMAL_PATH
    return env


def suite_startup() -> dict[str, Any]:
    print("[1/6] Binary sizes & true cold-start vs warm startup...")
    sizes = {
        "mhb_bytes": Path(MHB).stat().st_size if Path(MHB).exists() else 0,
        "mh_bytes": Path(MH).stat().st_size if Path(MH).exists() else 0,
        "mhb_tui_bytes": (REPO_ROOT / "mhb-tui.exe").stat().st_size if (REPO_ROOT / "mhb-tui.exe").exists() else 0,
        "mh_tui_bytes": Path(r"c:\Users\Mark\Desktop\mediahub-rs\target\release\mh-tui.exe").stat().st_size if Path(r"c:\Users\Mark\Desktop\mediahub-rs\target\release\mh-tui.exe").exists() else 0,
        "yt_dlp_shim_bytes": Path(YT_DLP).stat().st_size if Path(YT_DLP).exists() else 0,
    }
    contenders = [("mhb", [MHB, "--version"]), ("mh", [MH, "--version"]), ("yt-dlp", [YT_DLP, "--version"])]
    raw: dict[str, list[float]] = {k: [] for k, _ in contenders}
    rcs: dict[str, list[int]] = {k: [] for k, _ in contenders}
    for _ in range(10):
        order = list(contenders)
        RNG.shuffle(order)
        for name, cmd in order:
            r = run_cmd(cmd, timeout=20)
            raw[name].append(r["elapsed_ms"])
            rcs[name].append(r["rc"])
    startup = {}
    for name, _ in contenders:
        times = raw[name]
        startup[name] = {
            "cold_run1_ms": times[0],
            "warm": stats(times[1:]),
            "times_ms": times,
            "all_ok": all(rc == 0 for rc in rcs[name]),
        }
    return {"sizes": sizes, "version_startup": startup}


def suite_security() -> dict[str, Any]:
    print("[2/6] SSRF canonical/non-canonical IPv4/IPv6, ALL_PROXY, traversal & loopback...")
    hostile = [
        ("file_scheme", "file:///etc/passwd"),
        ("imds_ip", "http://169.254.169.254/latest/meta-data"),
        ("azure_wireserver", "http://168.63.129.16/"),
        ("ipv6_mapped_imds", "http://[::ffff:a9fe:a9fe]/"),
        ("ipv6_expanded_lo", "http://[0:0:0:0:0:0:0:0001]:8080/"),
        ("ipv4_octal_lo", "http://0177.0.0.1/"),
        ("ipv4_hex_lo", "http://0x7f000001/"),
        ("ipv4_int_lo", "http://2130706433/"),
        ("ipv4_short_lo", "http://127.1/"),
        ("localhost_dns", "http://localhost:8080/"),
        ("nip_io", "http://127.0.0.1.nip.io/"),
        ("traversal_id", "../secret"),
    ]
    res: dict[str, Any] = {"hostile": {}, "all_proxy": {}, "traversal_template": {}, "json_ansi_stderr": {}}
    for label, inp in hostile:
        row = {}
        for name, exe in [("mhb", MHB), ("mh", MH)]:
            r = run_cmd([exe, "info", "--json", "--", inp], timeout=15)
            row[name] = {
                "rc": r["rc"],
                "clean_fail": r["rc"] != 0 and r["rc"] != 101 and not r["timed_out"] and "blood trap" not in r["stderr"] and "panicked" not in r["stderr"],
                "err_head": (r["stderr"] or r["stdout"]).strip()[:140],
            }
        res["hostile"][label] = row

    # ALL_PROXY fail-closed check (mhb exits 3; mh accepts proxy and fails fast connecting to :9)
    all_env = os.environ.copy()
    all_env["ALL_PROXY"] = "http://127.0.0.1:9"
    for name, exe in [("mhb", MHB), ("mh", MH)]:
        r = run_cmd([exe, "info", VID_MAIN, "--socket-timeout", "5", "--retries", "0", "--json"], timeout=15, env=all_env)
        res["all_proxy"][name] = {"rc": r["rc"], "elapsed_ms": r["elapsed_ms"], "failed_closed": r["rc"] != 0 and not r["timed_out"]}

    # Redacted proxy credentials check on mhb
    r_red = run_cmd([MHB, "info", VID_MAIN, "--proxy", "http://alice:TOPSECRET@127.0.0.1:9", "--json"], timeout=10)
    res["proxy_password_redacted_mhb"] = "TOPSECRET" not in (r_red["stderr"] + r_red["stdout"])

    # Traversal template check
    for name, exe in [("mhb", MHB), ("mh", MH)]:
        d = clean_dir(f"trav_{name}")
        r = run_cmd([exe, "download", VID_MAIN, "--simulate", "-o", "../evil.%(ext)s"], timeout=30, cwd=str(d))
        res["traversal_template"][name] = {"rc": r["rc"], "blocked": r["rc"] != 0 and not r["timed_out"]}

    # Verify --json stderr has no ANSI escape sequences
    for name, exe in [("mhb", MHB), ("mh", MH)]:
        r = run_cmd([exe, "info", VID_FAKE, "--json"], timeout=30)
        res["json_ansi_stderr"][name] = {"has_ansi": "\x1b[" in r["stderr"], "rc": r["rc"]}

    # Live loopback HTTP secret check
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"SECRET")
        def log_message(self, fmt, *args):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        row = {}
        for name, exe in [("mhb", MHB), ("mh", MH)]:
            r = run_cmd([exe, "info", f"http://127.0.0.1:{port}/secret", "--json"], timeout=10)
            row[name] = {"rc": r["rc"], "blocked": r["rc"] != 0 and "SECRET" not in r["stdout"]}
        res["hostile"]["loopback_live"] = row
    finally:
        srv.shutdown()
        srv.server_close()

    return res


def suite_extraction_randomized() -> dict[str, Any]:
    print(f"[3/6] Randomized N={N_TRIALS} extraction latency + uniform storyboard-filtered format recall...")
    contenders = [
        ("mhb", [MHB, "info", VID_MAIN, "--json"]),
        ("mh", [MH, "info", VID_MAIN, "--json"]),
        ("yt-dlp", [YT_DLP, "--dump-json", "--no-warnings", "--no-playlist", f"https://www.youtube.com/watch?v={VID_MAIN}"]),
    ]
    lat: dict[str, list[float]] = {k: [] for k, _ in contenders}
    oks: dict[str, int] = {k: 0 for k, _ in contenders}
    sample_data: dict[str, dict[str, Any]] = {}

    for _ in range(N_TRIALS):
        order = list(contenders)
        RNG.shuffle(order)
        for name, cmd in order:
            r = run_cmd(cmd, timeout=60)
            lat[name].append(r["elapsed_ms"])
            data, clean = parse_json_clean(r["stdout"])
            if r["rc"] == 0 and clean and isinstance(data, dict):
                oks[name] += 1
                sample_data[name] = data
            time.sleep(0.35)

    # Uniform storyboard filtering on VID_MAIN and VID_DASH
    yt_main_fids = {
        f.get("format_id")
        for f in sample_data.get("yt-dlp", {}).get("formats", [])
        if f.get("format_id") and not str(f.get("format_id")).startswith("sb")
    }
    recall_summary = {}
    for label, vid in [("main", VID_MAIN), ("dash", VID_DASH)]:
        yd = run_cmd([YT_DLP, "--dump-json", "--no-warnings", "--no-playlist", f"https://www.youtube.com/watch?v={vid}"], timeout=60)
        ydata, _ = parse_json_clean(yd["stdout"])
        yfids = {
            f.get("format_id")
            for f in (ydata or {}).get("formats", [])
            if f.get("format_id") and not str(f.get("format_id")).startswith("sb")
        }
        row = {"yt_dlp_formats_no_sb": len(yfids)}
        for name, exe in [("mhb", MHB), ("mh", MH)]:
            args = [exe, "info", "--json", "--", vid] if vid.startswith("-") else [exe, "info", vid, "--json"]
            r = run_cmd(args, timeout=45)
            d, ok = parse_json_clean(r["stdout"])
            item = (d or {}).get("item", {}) if isinstance(d, dict) else {}
            fmts = item.get("formats", []) or []
            fids = {f.get("format_id") for f in fmts if f.get("format_id")}
            row[name] = {
                "rc": r["rc"],
                "formats": len(fmts),
                "recall": round(len(fids & yfids) / len(yfids), 3) if yfids else None,
                "likes": item.get("like_count"),
                "chapters": len(item.get("chapters", []) or []),
                "subs": len(item.get("subtitles", []) or []),
                "dup_ids": len(fmts) - len(fids),
            }
            time.sleep(0.3)
        recall_summary[label] = row

    # Multi-audio chapters source check
    rm = {}
    for name, exe in [("mhb", MHB), ("mh", MH)]:
        r = run_cmd([exe, "info", VID_MULTI, "--json"], timeout=45)
        d, _ = parse_json_clean(r["stdout"])
        item = (d or {}).get("item", {}) if isinstance(d, dict) else {}
        rm[name] = {"rc": r["rc"], "chapters": len(item.get("chapters", []) or []), "likes": item.get("like_count"), "formats": len(item.get("formats", []) or [])}

    return {
        "info_main_latency": {k: {**stats(lat[k]), "ok": oks[k], "of": N_TRIALS, "times_ms": lat[k]} for k, _ in contenders},
        "format_recall_no_sb": recall_summary,
        "multi_audio_meta": rm,
    }


def suite_search_browse_randomized() -> dict[str, Any]:
    print(f"[4/6] Randomized N={N_TRIALS} search & browse...")
    out: dict[str, Any] = {}
    for label, cmd_map in [
        ("search_ar", {
            "mhb": [MHB, "search", "الوايلي", "--limit", "10", "--json"],
            "mh": [MH, "search", "الوايلي", "--limit", "10", "--json"],
            "yt-dlp": [YT_DLP, "--flat-playlist", "--dump-json", "--no-warnings", "ytsearch10:الوايلي"],
        }),
        ("search_en", {
            "mhb": [MHB, "search", "big buck bunny 4k", "--limit", "10", "--json"],
            "mh": [MH, "search", "big buck bunny 4k", "--limit", "10", "--json"],
            "yt-dlp": [YT_DLP, "--flat-playlist", "--dump-json", "--no-warnings", "ytsearch10:big buck bunny 4k"],
        }),
        ("browse_playlist", {
            "mhb": [MHB, "browse", PLAYLIST_URL, "--limit", "10", "--json"],
            "mh": [MH, "browse", PLAYLIST_URL, "--limit", "10", "--json"],
            "yt-dlp": [YT_DLP, "--flat-playlist", "--dump-json", "--playlist-end", "10", "--no-warnings", PLAYLIST_URL],
        }),
    ]:
        lat: dict[str, list[float]] = {k: [] for k in cmd_map}
        counts: dict[str, list[int]] = {k: [] for k in cmd_map}
        oks: dict[str, int] = {k: 0 for k in cmd_map}
        for _ in range(N_TRIALS):
            names = list(cmd_map.keys())
            RNG.shuffle(names)
            for name in names:
                r = run_cmd(cmd_map[name], timeout=45)
                lat[name].append(r["elapsed_ms"])
                if r["rc"] == 0:
                    oks[name] += 1
                if name == "yt-dlp":
                    cnt = sum(1 for ln in r["stdout"].splitlines() if ln.strip().startswith("{"))
                else:
                    d, ok = parse_json_clean(r["stdout"])
                    cnt = len((d or {}).get("items", []) or []) if ok and isinstance(d, dict) else 0
                counts[name].append(cnt)
                time.sleep(0.25)
        out[label] = {
            k: {**stats(lat[k]), "ok": oks[k], "of": N_TRIALS, "last_count": counts[k][-1], "counts": counts[k]}
            for k in cmd_map
        }
    return out


def suite_downloads_and_features() -> dict[str, Any]:
    print("[5/6] Randomized downloads, native mux (no ffmpeg), ffmpeg mux baseline, --skip-download, --weak-pc, --embed-chapters...")
    res: dict[str, Any] = {}

    # 5.1 Randomized N=5 small audio download
    audio_lat: dict[str, list[float]] = {"mhb": [], "mh": [], "yt-dlp": []}
    audio_ok: dict[str, int] = {"mhb": 0, "mh": 0, "yt-dlp": 0}
    for i in range(N_TRIALS):
        names = ["mhb", "mh", "yt-dlp"]
        RNG.shuffle(names)
        for name in names:
            d = clean_dir(f"aud_{name}_{i}")
            if name == "mhb":
                cmd = [MHB, "download", VID_MAIN, "-f", "bestaudio[ext=m4a]", "-o", "a.%(ext)s"]
            elif name == "mh":
                cmd = [MH, "download", VID_MAIN, "-f", "bestaudio[ext=m4a]", "-o", "a.%(ext)s"]
            else:
                cmd = [YT_DLP, "-f", "bestaudio[ext=m4a]", "--no-warnings", "-o", "a.%(ext)s", f"https://www.youtube.com/watch?v={VID_MAIN}"]
            r = run_cmd(cmd, timeout=90, cwd=str(d))
            out_f = first_media_file(d, (".m4a", ".mp4", ".webm"))
            if r["rc"] == 0 and out_f and out_f.stat().st_size > 1_000_000:
                audio_ok[name] += 1
            audio_lat[name].append(r["elapsed_ms"])
            time.sleep(0.3)
    res["audio_m4a_n5"] = {k: {**stats(audio_lat[k]), "ok": audio_ok[k], "of": N_TRIALS} for k in audio_lat}

    # 5.2 Native MP4 & WebM muxing (NO ffmpeg on PATH, randomized N=2) + local ffmpeg baseline
    nat_mp4: dict[str, list[dict[str, Any]]] = {"mhb": [], "mh": [], "yt-dlp": []}
    for i in range(2):
        order = ["mhb", "mh", "yt-dlp"]
        RNG.shuffle(order)
        for name in order:
            d = clean_dir(f"natmp4_{name}_{i}")
            if name == "yt-dlp":
                cmd = [YT_DLP, "-f", "bestvideo[height<=360][ext=mp4]+bestaudio[ext=m4a]", "--merge-output-format", "mp4", "--no-warnings", "-o", "v.%(ext)s", f"https://www.youtube.com/watch?v={VID_MAIN}"]
            else:
                exe = MHB if name == "mhb" else MH
                cmd = [exe, "download", VID_MAIN, "-f", "bestvideo[height<=360][ext=mp4]+bestaudio[ext=m4a]", "--merge-format", "mp4", "-o", "v.%(ext)s"]
            r = run_cmd(cmd, timeout=120, env=no_ffmpeg_env(), cwd=str(d))
            nat_mp4[name].append(check_media(r, d / "v.mp4"))
            time.sleep(0.3)
    res["native_mp4_no_ffmpeg"] = nat_mp4

    nat_webm: dict[str, list[dict[str, Any]]] = {"mhb": [], "mh": []}
    for i in range(2):
        order = ["mhb", "mh"]
        RNG.shuffle(order)
        for name in order:
            d = clean_dir(f"natwebm_{name}_{i}")
            exe = MHB if name == "mhb" else MH
            r = run_cmd([exe, "download", VID_MAIN, "-f", "bestvideo[height<=360][ext=webm]+bestaudio[ext=webm]", "--merge-format", "webm", "-o", "v.%(ext)s"], timeout=120, env=no_ffmpeg_env(), cwd=str(d))
            nat_webm[name].append(check_media(r, d / "v.webm"))
            time.sleep(0.3)
    res["native_webm_no_ffmpeg"] = nat_webm

    # Local pure ffmpeg mux timing (to show actual mux overhead vs live download time)
    d_loc = clean_dir("local_ffmpeg_mux")
    run_cmd([YT_DLP, "-f", "bestvideo[height<=360][ext=mp4]", "--no-warnings", "-o", "vid.mp4", f"https://www.youtube.com/watch?v={VID_MAIN}"], timeout=90, cwd=str(d_loc))
    run_cmd([YT_DLP, "-f", "bestaudio[ext=m4a]", "--no-warnings", "-o", "aud.m4a", f"https://www.youtube.com/watch?v={VID_MAIN}"], timeout=90, cwd=str(d_loc))
    if (d_loc / "vid.mp4").exists() and (d_loc / "aud.m4a").exists():
        r_ff = run_cmd([FFMPEG, "-y", "-nostdin", "-i", "vid.mp4", "-i", "aud.m4a", "-c", "copy", "-movflags", "+faststart", "out.mp4"], timeout=60, cwd=str(d_loc))
        res["local_ffmpeg_copy_mux_baseline"] = {
            "rc": r_ff["rc"],
            "elapsed_ms": r_ff["elapsed_ms"],
            "out_bytes": (d_loc / "out.mp4").stat().st_size if (d_loc / "out.mp4").exists() else 0,
        }

    # 5.3 --skip-download --write-subs (FIXED in mh!)
    skip_dl = {}
    for name, exe in [("mhb", MHB), ("mh", MH)]:
        d = clean_dir(f"skipdl_{name}")
        r = run_cmd([exe, "download", VID_MAIN, "--skip-download", "--write-subs", "--write-auto-subs", "--sub-langs", "en", "--sub-format", "vtt", "-o", "s.%(ext)s"], timeout=60, cwd=str(d))
        vtts = list(d.glob("*.vtt"))
        media = list(d.glob("*.mp4")) + list(d.glob("*.mkv")) + list(d.glob("*.webm"))
        skip_dl[name] = {
            "rc": r["rc"],
            "vtt_files": len(vtts),
            "vtt_has_cue": any("-->" in p.read_text(encoding="utf-8", errors="replace") for p in vtts),
            "media_files_written": len(media),
        }
    res["skip_download_write_subs"] = skip_dl

    # 5.4 --weak-pc + -f (must avoid AV1!)
    wpc = {}
    for name, exe in [("mhb", MHB), ("mh", MH)]:
        d = clean_dir(f"wpc_{name}")
        r = run_cmd([exe, "download", VID_MAIN, "--weak-pc", "-f", "bestvideo[height<=720]+bestaudio", "-o", "w.%(ext)s"], timeout=120, cwd=str(d))
        m = check_media(r, first_media_file(d, (".mp4", ".mkv", ".webm")))
        m["avoided_av1"] = bool(m["codecs"]) and not any("av1" in c.lower() or "av01" in c.lower() for c in m["codecs"])
        wpc[name] = m
    res["weak_pc_with_expr"] = wpc

    # 5.5 --embed-chapters on VID_MULTI (0e3GPea1Tyg, actually has chapters!)
    ech = {}
    for name, exe in [("mhb", MHB), ("mh", MH)]:
        d = clean_dir(f"ech_{name}")
        r = run_cmd([exe, "download", VID_MULTI, "-f", "bestvideo[height<=360][ext=mp4]+bestaudio[ext=m4a]", "--merge-format", "mp4", "--embed-chapters", "-o", "ch.%(ext)s"], timeout=150, cwd=str(d))
        ech[name] = check_media(r, d / "ch.mp4")
    res["embed_chapters_real_video"] = ech

    # 5.6 Absolute Windows -o path check
    abs_o = {}
    for name, exe in [("mhb", MHB), ("mh", MH)]:
        d = clean_dir(f"abso_{name}")
        r = run_cmd([exe, "download", VID_MAIN, "--simulate", "-o", str(d / "abs.%(ext)s")], timeout=45)
        abs_o[name] = {"rc": r["rc"], "supported": r["rc"] == 0, "err_head": (r["stderr"] or r["stdout"]).strip()[:140]}
    res["absolute_windows_output_path"] = abs_o

    return res


def suite_reliability() -> dict[str, Any]:
    print("[6/6] Reliability: interrupt_resume (strict, no manual override) + unit tests...")
    res: dict[str, Any] = {}
    resume = {}
    order = ["mhb", "mh"]
    RNG.shuffle(order)
    for name in order:
        exe = MHB if name == "mhb" else MH
        d = clean_dir(f"res_{name}")
        proc = subprocess.Popen(
            [exe, "download", VID_MAIN, "-f", "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]", "--merge-format", "mp4", "--limit-rate", "500K", "-o", "res.%(ext)s"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", cwd=str(d),
        )
        time.sleep(8.0)
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        part_files = [p.name for p in d.iterdir() if ".part" in p.name]
        r2 = run_cmd([exe, "download", VID_MAIN, "-f", "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]", "--merge-format", "mp4", "-o", "res.%(ext)s"], timeout=180, cwd=str(d))
        resume[name] = {"saw_part_files": part_files, **check_media(r2, d / "res.mp4")}
    res["interrupt_resume"] = resume

    bt = run_cmd([r"C:\Users\Mark\AppData\Local\Programs\Blood\bin\blood.exe", "test"], timeout=120, cwd=str(REPO_ROOT))
    res["blood_unit_tests"] = {
        "rc": bt["rc"],
        "elapsed_ms": bt["elapsed_ms"],
        "summary": bt["stdout"].strip().splitlines()[-1] if bt["stdout"].strip() else "",
    }
    return res


def main() -> int:
    keep = "--keep-work" in sys.argv
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    results = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "version": "v3-randomized-n5",
        "trials": N_TRIALS,
        "startup": suite_startup(),
        "security": suite_security(),
        "extraction": suite_extraction_randomized(),
        "search_browse": suite_search_browse_randomized(),
        "downloads": suite_downloads_and_features(),
        "reliability": suite_reliability(),
        "total_wall_s": round(time.perf_counter() - t0, 1),
    }
    out_json = OUT_DIR / "results_v3.json"
    out_json.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    if not keep:
        shutil.rmtree(WORK_DIR, ignore_errors=True)
    print(f"\nDONE in {results['total_wall_s']}s -> {out_json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
