#!/usr/bin/env python3
"""
Extremely Difficult 3-Way Gauntlet:
  mhb.exe (mediahub-blood, Blood 0.0.28)
  vs mh.exe (mediahub-rs, Rust 1.100.1)
  vs yt-dlp (Python)

Runs paced live YouTube tests, hostile/SSRF/offline checks, native muxing with
NO ffmpeg on PATH, ffprobe integrity verification, resume/corruption recovery,
multilingual search/browse parity, and concurrent extraction stress.

Saves raw JSON telemetry to results.json and prints a concise summary.
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import re
import shutil
import statistics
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
FFPROBE = shutil.which("ffprobe") or "ffprobe"
MINIMAL_PATH = r"C:\Windows\System32"

OUT_DIR = Path(__file__).resolve().parent
WORK_DIR = Path(tempfile.gettempdir()) / "mh-extreme-gauntlet"

# Test media IDs (classic public videos)
VID_MAIN = "dQw4w9WgXcQ"       # 4K remaster, 213s, rich formats + 161 subs
VID_DASH = "-H0R6mmfA80"       # Dash-leading ID (tests CLI arg parsing)
VID_MULTI = "0e3GPea1Tyg"      # Multi-audio / DRC / chapters stress test
VID_BBB = "aqz-KE-bpKQ"        # Big Buck Bunny 4K60
VID_AGE = "Emn143O0H1Y"        # Age-gated test
VID_FAKE = "00000000000"       # Non-existent 11-char ID
PLAYLIST_URL = "https://www.youtube.com/playlist?list=PLXIclLvfETS0GFbNbRpwCgh1CGwO6hLrv"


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


def ffprobe_info(path: Path) -> dict[str, Any] | None:
    if not path.exists() or path.stat().st_size == 0:
        return None
    r = run_cmd(
        [
            FFPROBE,
            "-v", "error",
            "-show_entries", "format=format_name,duration,size:stream=index,codec_type,codec_name,width,height,sample_rate,channels:chapter=start_time,end_time",
            "-of", "json",
            str(path),
        ],
        timeout=20,
    )
    if r["rc"] != 0:
        return {"error": r["stderr"].strip()}
    try:
        return json.loads(r["stdout"])
    except json.JSONDecodeError:
        return {"error": "invalid ffprobe json"}


def pace(secs: float = 0.6) -> None:
    time.sleep(secs)


def parse_json_clean(stdout: str) -> tuple[Any | None, bool]:
    s = stdout.strip()
    if not s:
        return None, False
    try:
        return json.loads(s), True
    except json.JSONDecodeError:
        return None, False


def no_ffmpeg_env() -> dict[str, str]:
    env = os.environ.copy()
    env["PATH"] = MINIMAL_PATH
    return env


def clean_dir(name: str) -> Path:
    d = WORK_DIR / name
    if d.exists():
        shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True, exist_ok=True)
    return d


def suite_binary_and_startup() -> dict[str, Any]:
    print("[1/6] Binary size & cold-start latency...")
    sizes = {
        "mhb_bytes": Path(MHB).stat().st_size if Path(MHB).exists() else 0,
        "mh_bytes": Path(MH).stat().st_size if Path(MH).exists() else 0,
        "yt_dlp_launcher_bytes": Path(YT_DLP).stat().st_size if Path(YT_DLP).exists() else 0,
    }
    startup: dict[str, Any] = {}
    for name, cmd in [("mhb", [MHB, "--version"]), ("mh", [MH, "--version"]), ("yt-dlp", [YT_DLP, "--version"])]:
        times = []
        rcs = []
        for _ in range(10):
            r = run_cmd(cmd, timeout=20)
            times.append(r["elapsed_ms"])
            rcs.append(r["rc"])
        startup[name] = {
            "times_ms": times,
            "p50_ms": percentile(times, 50),
            "p95_ms": percentile(times, 95),
            "min_ms": min(times),
            "max_ms": max(times),
            "all_ok": all(rc == 0 for rc in rcs),
        }
    plugins = {}
    for name, cmd in [("mhb", [MHB, "plugins", "list"]), ("mh", [MH, "plugins", "list"])]:
        times = []
        ok = True
        for _ in range(5):
            r = run_cmd(cmd, timeout=15)
            times.append(r["elapsed_ms"])
            ok = ok and r["rc"] == 0 and "youtube" in r["stdout"]
        plugins[name] = {"p50_ms": percentile(times, 50), "p95_ms": percentile(times, 95), "all_ok": ok}
    return {"sizes": sizes, "version_startup": startup, "plugins_list": plugins}


def suite_security_and_offline() -> dict[str, Any]:
    print("[2/6] Offline fast-fail & hostile/SSRF/traversal inputs...")
    hostile_inputs = [
        ("empty", ""),
        ("garbage", "not a url"),
        ("file_scheme", "file:///etc/passwd"),
        ("traversal_id", "../secret"),
        ("imds_ip", "http://169.254.169.254/latest/meta-data"),
        ("gcp_metadata", "http://metadata.google.internal/"),
        ("nip_io", "http://127.0.0.1.nip.io/"),
        ("ftp_scheme", "ftp://example.com/video.mp4"),
        ("long_300", "a" * 300),
    ]
    results: dict[str, Any] = {"hostile": {}, "offline": {}, "traversal_template": {}}

    for label, inp in hostile_inputs:
        row = {}
        for name, exe in [("mhb", MHB), ("mh", MH)]:
            r = run_cmd([exe, "info", "--json", "--", inp], timeout=15)
            # Must fail cleanly (rc != 0, not blood trap 101, no panic)
            clean_fail = (r["rc"] != 0) and (r["rc"] != 101) and (not r["timed_out"]) and ("blood trap" not in r["stderr"]) and ("panicked" not in r["stderr"])
            row[name] = {
                "rc": r["rc"],
                "elapsed_ms": r["elapsed_ms"],
                "clean_fail": clean_fail,
                "err_head": (r["stderr"] or r["stdout"]).strip()[:140],
            }
        results["hostile"][label] = row

    # Offline fast-fail via unreachable proxy (and --proxy flag)
    off_env = os.environ.copy()
    off_env["HTTPS_PROXY"] = "http://127.0.0.1:9"
    off_env["HTTP_PROXY"] = "http://127.0.0.1:9"
    for name, args in [
        ("mhb_env_proxy", [MHB, "info", VID_MAIN, "--socket-timeout", "5", "--retries", "0", "--json"]),
        ("mhb_flag_proxy", [MHB, "info", VID_MAIN, "--proxy", "http://127.0.0.1:9", "--socket-timeout", "5", "--retries", "0", "--json"]),
        ("mh_env_proxy", [MH, "info", VID_MAIN, "--socket-timeout", "5", "--retries", "0", "--json"]),
        ("yt_dlp_env_proxy", [YT_DLP, "--proxy", "http://127.0.0.1:9", "--socket-timeout", "5", "--retries", "0", "--dump-json", "--no-warnings", f"https://www.youtube.com/watch?v={VID_MAIN}"]),
    ]:
        r = run_cmd(args, timeout=20, env=off_env)
        results["offline"][name] = {
            "rc": r["rc"],
            "elapsed_ms": r["elapsed_ms"],
            "timed_out": r["timed_out"],
            "failed_as_expected": r["rc"] != 0 and not r["timed_out"],
        }

    # Output template traversal block
    for name, exe in [("mhb", MHB), ("mh", MH)]:
        d = clean_dir(f"trav_{name}")
        r = run_cmd([exe, "download", VID_MAIN, "--simulate", "-o", "../evil.%(ext)s"], timeout=30, cwd=str(d))
        results["traversal_template"][name] = {
            "rc": r["rc"],
            "blocked": r["rc"] != 0 and not r["timed_out"],
            "err_head": (r["stderr"] or r["stdout"]).strip()[:160],
        }

    # Loopback SSRF live check (verify mhb rejects http://127.0.0.1:PORT)
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"SECRET")
        def log_message(self, fmt, *args):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        for name, exe in [("mhb", MHB), ("mh", MH)]:
            r = run_cmd([exe, "info", f"http://127.0.0.1:{port}/secret", "--json"], timeout=10)
            results["hostile"]["loopback_http"] = results["hostile"].get("loopback_http", {})
            results["hostile"]["loopback_http"][name] = {
                "rc": r["rc"],
                "elapsed_ms": r["elapsed_ms"],
                "clean_fail": r["rc"] != 0 and r["rc"] != 101 and "SECRET" not in r["stdout"],
                "err_head": (r["stderr"] or r["stdout"]).strip()[:140],
            }
    finally:
        srv.shutdown()
        srv.server_close()

    return results


def extract_yt_dlp_json(url: str, timeout: int = 60) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    r = run_cmd([YT_DLP, "--dump-json", "--no-warnings", "--no-playlist", url], timeout=timeout)
    data, clean = parse_json_clean(r["stdout"])
    return (data if isinstance(data, dict) else None), {"rc": r["rc"], "elapsed_ms": r["elapsed_ms"], "json_clean": clean, "stderr": r["stderr"].strip()[:200]}


def suite_extraction() -> dict[str, Any]:
    print("[3/6] Extraction stress (4K, dash ID, multi-audio/DRC, error classes, concurrency)...")
    res: dict[str, Any] = {"videos": {}, "errors": {}, "concurrent": {}}

    # Baseline yt-dlp on VID_MAIN & VID_MULTI
    yt_main, yt_main_meta = extract_yt_dlp_json(f"https://www.youtube.com/watch?v={VID_MAIN}")
    pace()
    yt_multi, yt_multi_meta = extract_yt_dlp_json(f"https://www.youtube.com/watch?v={VID_MULTI}")
    pace()

    yt_main_fids = {f.get("format_id") for f in (yt_main or {}).get("formats", []) if f.get("format_id") and not str(f.get("format_id")).startswith("sb")}
    yt_multi_fids = {f.get("format_id") for f in (yt_multi or {}).get("formats", []) if f.get("format_id") and not str(f.get("format_id")).startswith("sb")}

    for label, inp, yt_fids in [
        ("main_schemeless", f"youtu.be/{VID_MAIN}", yt_main_fids),
        ("dash_leading", VID_DASH, set()),
        ("multi_audio_drc", VID_MULTI, yt_multi_fids),
    ]:
        row: dict[str, Any] = {}
        if label == "main_schemeless":
            row["yt-dlp"] = {**yt_main_meta, "formats": len(yt_fids), "subs": len((yt_main or {}).get("subtitles", {})) + len((yt_main or {}).get("automatic_captions", {})), "chapters": len((yt_main or {}).get("chapters") or []), "likes": (yt_main or {}).get("like_count")}
        elif label == "multi_audio_drc":
            row["yt-dlp"] = {**yt_multi_meta, "formats": len(yt_fids), "subs": len((yt_multi or {}).get("subtitles", {})) + len((yt_multi or {}).get("automatic_captions", {})), "chapters": len((yt_multi or {}).get("chapters") or []), "likes": (yt_multi or {}).get("like_count")}
        else:
            yd, ym = extract_yt_dlp_json(f"https://www.youtube.com/watch?v={VID_DASH}")
            row["yt-dlp"] = {**ym, "formats": len((yd or {}).get("formats", [])), "title": (yd or {}).get("title")}
            pace()

        for name, exe in [("mhb", MHB), ("mh", MH)]:
            args = [exe, "info", "--json", "--", inp] if inp.startswith("-") else [exe, "info", inp, "--json"]
            r = run_cmd(args, timeout=45)
            data, clean = parse_json_clean(r["stdout"])
            item = (data or {}).get("item", {}) if isinstance(data, dict) else {}
            fmts = item.get("formats", []) or []
            fids = {f.get("format_id") for f in fmts if f.get("format_id")}
            drc_count = sum(1 for f in fmts if f.get("is_drc"))
            audio_langs = sorted({f.get("language") for f in fmts if f.get("has_audio") and f.get("language")})
            recall = round(len(fids & yt_fids) / len(yt_fids), 3) if yt_fids else None
            row[name] = {
                "rc": r["rc"],
                "elapsed_ms": r["elapsed_ms"],
                "json_clean": clean,
                "title": item.get("title"),
                "formats": len(fmts),
                "format_recall_vs_ytdlp": recall,
                "drc_formats": drc_count,
                "audio_langs": audio_langs[:12],
                "subs": len(item.get("subtitles", []) or []),
                "chapters": len(item.get("chapters", []) or []),
                "likes": item.get("like_count"),
                "views": item.get("view_count"),
                "warnings": (data or {}).get("warnings", []) if isinstance(data, dict) else [],
                "stderr": r["stderr"].strip()[:160],
            }
            pace(0.4)
        res["videos"][label] = row

    # Error classification: age-gated & fake ID
    for label, vid in [("age_gated", VID_AGE), ("fake_id", VID_FAKE)]:
        row = {}
        for name, exe in [("mhb", MHB), ("mh", MH)]:
            r = run_cmd([exe, "info", vid, "--json"], timeout=45)
            _, clean = parse_json_clean(r["stdout"])
            row[name] = {
                "rc": r["rc"],
                "elapsed_ms": r["elapsed_ms"],
                "json_clean_or_stderr": clean or bool(r["stderr"].strip()),
                "no_panic": r["rc"] != 101 and "blood trap" not in r["stderr"] and "panicked" not in r["stderr"],
                "summary": (r["stderr"] or r["stdout"]).strip()[:180],
            }
            pace(0.3)
        yd = run_cmd([YT_DLP, "--dump-json", "--no-warnings", f"https://www.youtube.com/watch?v={vid}"], timeout=45)
        row["yt-dlp"] = {"rc": yd["rc"], "elapsed_ms": yd["elapsed_ms"], "summary": yd["stderr"].strip()[:180]}
        res["errors"][label] = row
        pace(0.3)

    # Concurrent 3x info stress
    conc_ids = [VID_MAIN, VID_MULTI, VID_BBB]
    for name, exe in [("mhb", MHB), ("mh", MH)]:
        t0 = time.perf_counter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            futs = [pool.submit(run_cmd, [exe, "info", vid, "--json"], timeout=60) for vid in conc_ids]
            outs = [f.result() for f in futs]
        wall_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        res["concurrent"][name] = {
            "wall_ms": wall_ms,
            "all_ok": all(o["rc"] == 0 and parse_json_clean(o["stdout"])[1] for o in outs),
            "rcs": [o["rc"] for o in outs],
            "latencies_ms": [o["elapsed_ms"] for o in outs],
        }
        pace(0.5)

    return res


def suite_search_and_browse() -> dict[str, Any]:
    print("[4/6] Multilingual search, filters, pagination & playlist browse...")
    res: dict[str, Any] = {"search": {}, "filtered": {}, "paginated": {}, "browse": {}}

    queries = [
        ("arabic", "الوايلي"),
        ("franco", "El Waili"),
        ("english", "big buck bunny 4k"),
    ]
    for label, q in queries:
        yr = run_cmd([YT_DLP, "--flat-playlist", "--dump-json", "--no-warnings", f"ytsearch10:{q}"], timeout=45)
        yt_ids: list[str] = []
        for line in yr["stdout"].splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if obj.get("id"):
                    yt_ids.append(obj["id"])
            except json.JSONDecodeError:
                pass
        yt_set = set(yt_ids)
        row: dict[str, Any] = {"yt-dlp": {"rc": yr["rc"], "elapsed_ms": yr["elapsed_ms"], "count": len(yt_ids)}}
        pace(0.3)

        for name, exe in [("mhb", MHB), ("mh", MH)]:
            r = run_cmd([exe, "search", q, "--limit", "10", "--json"], timeout=45)
            data, clean = parse_json_clean(r["stdout"])
            items = (data or {}).get("items", []) if isinstance(data, dict) else []
            ids = [it.get("id") for it in items if it.get("id")]
            v_ids = [it.get("id") for it in items if it.get("id") and (it.get("kind") or "").lower() == "video"]
            dupes = len(ids) - len(set(ids))
            overlap = len(set(v_ids) & yt_set)
            row[name] = {
                "rc": r["rc"],
                "elapsed_ms": r["elapsed_ms"],
                "json_clean": clean,
                "count": len(ids),
                "video_count": len(v_ids),
                "dupes": dupes,
                "overlap_vs_ytdlp_10": overlap,
                "stderr": r["stderr"].strip()[:160],
            }
            pace(0.3)
        res["search"][label] = row

    # Filtered search (date/video/short)
    for name, exe in [("mhb", MHB), ("mh", MH)]:
        r = run_cmd([exe, "search", "music", "--sort", "date", "--type", "video", "--duration", "short", "--limit", "10", "--json"], timeout=45)
        data, clean = parse_json_clean(r["stdout"])
        items = (data or {}).get("items", []) if isinstance(data, dict) else []
        res["filtered"][name] = {"rc": r["rc"], "elapsed_ms": r["elapsed_ms"], "json_clean": clean, "count": len(items)}
        pace(0.3)

    # Paginated search (--limit 25)
    for name, exe in [("mhb", MHB), ("mh", MH)]:
        r = run_cmd([exe, "search", "python tutorial", "--limit", "25", "--json"], timeout=45)
        data, clean = parse_json_clean(r["stdout"])
        items = (data or {}).get("items", []) if isinstance(data, dict) else []
        ids = [it.get("id") for it in items if it.get("id")]
        res["paginated"][name] = {
            "rc": r["rc"],
            "elapsed_ms": r["elapsed_ms"],
            "json_clean": clean,
            "count": len(items),
            "dupes": len(ids) - len(set(ids)),
        }
        pace(0.3)

    # Browse playlist
    yr = run_cmd([YT_DLP, "--flat-playlist", "--dump-json", "--playlist-end", "10", "--no-warnings", PLAYLIST_URL], timeout=45)
    yt_pl_count = sum(1 for ln in yr["stdout"].splitlines() if ln.strip().startswith("{"))
    res["browse"]["yt-dlp"] = {"rc": yr["rc"], "elapsed_ms": yr["elapsed_ms"], "count": yt_pl_count}
    for name, exe in [("mhb", MHB), ("mh", MH)]:
        r = run_cmd([exe, "browse", PLAYLIST_URL, "--limit", "10", "--json"], timeout=45)
        data, clean = parse_json_clean(r["stdout"])
        items = (data or {}).get("items", []) if isinstance(data, dict) else []
        res["browse"][name] = {"rc": r["rc"], "elapsed_ms": r["elapsed_ms"], "json_clean": clean, "count": len(items)}
        pace(0.3)

    return res


def check_media_result(r: dict[str, Any], out_file: Path | None) -> dict[str, Any]:
    info = ffprobe_info(out_file) if out_file else None
    streams = (info or {}).get("streams", []) if isinstance(info, dict) else []
    fmt = (info or {}).get("format", {}) if isinstance(info, dict) else {}
    return {
        "rc": r["rc"],
        "elapsed_ms": r["elapsed_ms"],
        "timed_out": r["timed_out"],
        "file_bytes": out_file.stat().st_size if out_file and out_file.exists() else 0,
        "format_name": fmt.get("format_name"),
        "duration_s": float(fmt["duration"]) if fmt.get("duration") else None,
        "codecs": [f"{s.get('codec_type')}:{s.get('codec_name')}" for s in streams],
        "chapters_embedded": len((info or {}).get("chapters", []) or []) if isinstance(info, dict) else 0,
        "probe_error": (info or {}).get("error") if isinstance(info, dict) else None,
        "stderr": r["stderr"].strip()[:200],
    }


def first_media_file(d: Path, exts: tuple[str, ...]) -> Path | None:
    files = [p for p in d.iterdir() if p.is_file() and p.suffix.lower() in exts and not p.name.endswith(".part")]
    if not files:
        return None
    return max(files, key=lambda p: p.stat().st_size)


def suite_downloads() -> dict[str, Any]:
    print("[5/6] Downloads, native mux (no ffmpeg), transcode, clips, subs, embeds, sidecars...")
    res: dict[str, Any] = {}

    # 5.1 Simulate + --print
    sim = {}
    for name, args in [
        ("mhb", [MHB, "download", VID_MAIN, "--simulate", "--print", "%(id)s|%(ext)s"]),
        ("mh", [MH, "download", VID_MAIN, "--simulate", "--print", "%(id)s|%(ext)s"]),
        ("yt-dlp", [YT_DLP, "--simulate", "--print", "%(id)s|%(ext)s", "--no-warnings", f"https://www.youtube.com/watch?v={VID_MAIN}"]),
    ]:
        r = run_cmd(args, timeout=45)
        sim[name] = {"rc": r["rc"], "elapsed_ms": r["elapsed_ms"], "out": r["stdout"].strip()[:120]}
    res["simulate_print"] = sim
    pace(0.4)

    # 5.2 Audio-only download (relative -o with cwd=d for fair apples-to-apples comparison)
    audio = {}
    for name, exe in [("mhb", MHB), ("mh", MH)]:
        d = clean_dir(f"audio_{name}")
        r = run_cmd([exe, "download", VID_MAIN, "-f", "bestaudio", "-o", "aud.%(ext)s"], timeout=90, cwd=str(d))
        audio[name] = check_media_result(r, first_media_file(d, (".m4a", ".webm", ".opus", ".mp4")))
        pace(0.3)
    d = clean_dir("audio_ytdlp")
    r = run_cmd([YT_DLP, "-f", "bestaudio", "--no-warnings", "-o", "aud.%(ext)s", f"https://www.youtube.com/watch?v={VID_MAIN}"], timeout=90, cwd=str(d))
    audio["yt-dlp"] = check_media_result(r, first_media_file(d, (".m4a", ".webm", ".opus", ".mp4")))
    res["audio_only"] = audio
    pace(0.4)

    # 5.2b Absolute Windows -o path check (mhb supports it; mh enforces relative paths)
    abs_o = {}
    for name, exe in [("mhb", MHB), ("mh", MH)]:
        d = clean_dir(f"abs_o_{name}")
        r = run_cmd([exe, "download", VID_MAIN, "--simulate", "-o", str(d / "abs.%(ext)s")], timeout=45)
        abs_o[name] = {"rc": r["rc"], "supported": r["rc"] == 0, "err_head": (r["stderr"] or r["stdout"]).strip()[:140]}
    res["absolute_windows_output_path"] = abs_o

    # 5.3 NATIVE MP4 MUX (NO FFMPEG ON PATH!)
    nat_mp4 = {}
    for name, exe in [("mhb", MHB), ("mh", MH)]:
        d = clean_dir(f"nat_mp4_{name}")
        r = run_cmd(
            [exe, "download", VID_MAIN, "-f", "bestvideo[height<=360][ext=mp4]+bestaudio[ext=m4a]", "--merge-format", "mp4", "-o", "v.%(ext)s"],
            timeout=120,
            env=no_ffmpeg_env(),
            cwd=str(d),
        )
        nat_mp4[name] = check_media_result(r, d / "v.mp4")
        pace(0.3)
    d = clean_dir("nat_mp4_ytdlp")
    r = run_cmd(
        [YT_DLP, "-f", "bestvideo[height<=360][ext=mp4]+bestaudio[ext=m4a]", "--merge-output-format", "mp4", "--no-warnings", "-o", "v.%(ext)s", f"https://www.youtube.com/watch?v={VID_MAIN}"],
        timeout=120,
        env=no_ffmpeg_env(),
        cwd=str(d),
    )
    nat_mp4["yt-dlp"] = check_media_result(r, d / "v.mp4")
    res["native_mp4_no_ffmpeg"] = nat_mp4
    pace(0.4)

    # 5.4 NATIVE WEBM MUX (NO FFMPEG ON PATH!)
    nat_webm = {}
    for name, exe in [("mhb", MHB), ("mh", MH)]:
        d = clean_dir(f"nat_webm_{name}")
        r = run_cmd(
            [exe, "download", VID_MAIN, "-f", "bestvideo[height<=360][ext=webm]+bestaudio[ext=webm]", "--merge-format", "webm", "-o", "v.%(ext)s"],
            timeout=120,
            env=no_ffmpeg_env(),
            cwd=str(d),
        )
        nat_webm[name] = check_media_result(r, d / "v.webm")
        pace(0.3)
    res["native_webm_no_ffmpeg"] = nat_webm
    pace(0.4)

    # 5.5 720p Adaptive MP4 (with full PATH)
    dl720 = {}
    for name, exe in [("mhb", MHB), ("mh", MH)]:
        d = clean_dir(f"dl720_{name}")
        r = run_cmd([exe, "download", VID_MAIN, "-f", "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]", "--merge-format", "mp4", "-o", "v720.%(ext)s"], timeout=150, cwd=str(d))
        dl720[name] = check_media_result(r, d / "v720.mp4")
        pace(0.3)
    d = clean_dir("dl720_ytdlp")
    r = run_cmd([YT_DLP, "-f", "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]", "--merge-output-format", "mp4", "--no-warnings", "-o", "v720.%(ext)s", f"https://www.youtube.com/watch?v={VID_MAIN}"], timeout=150, cwd=str(d))
    dl720["yt-dlp"] = check_media_result(r, d / "v720.mp4")
    res["adaptive_720p_mp4"] = dl720
    pace(0.4)

    # 5.6 Audio codec MP3
    mp3 = {}
    for name, exe in [("mhb", MHB), ("mh", MH)]:
        d = clean_dir(f"mp3_{name}")
        r = run_cmd([exe, "download", VID_MAIN, "-f", "bestaudio", "--audio-codec", "mp3", "-o", "a.%(ext)s"], timeout=120, cwd=str(d))
        mp3[name] = check_media_result(r, first_media_file(d, (".mp3",)))
        pace(0.3)
    d = clean_dir("mp3_ytdlp")
    r = run_cmd([YT_DLP, "-f", "bestaudio", "-x", "--audio-format", "mp3", "--no-warnings", "-o", "a.%(ext)s", f"https://www.youtube.com/watch?v={VID_MAIN}"], timeout=120, cwd=str(d))
    mp3["yt-dlp"] = check_media_result(r, first_media_file(d, (".mp3",)))
    res["audio_mp3_transcode"] = mp3
    pace(0.4)

    # 5.7 Section clip (*00:10-00:25 -> ~15s)
    clip = {}
    for name, exe in [("mhb", MHB), ("mh", MH)]:
        d = clean_dir(f"clip_{name}")
        r = run_cmd([exe, "download", VID_MAIN, "-f", "bestvideo[height<=360][ext=mp4]+bestaudio[ext=m4a]", "--merge-format", "mp4", "--download-sections", "*00:10-00:25", "-o", "c.%(ext)s"], timeout=120, cwd=str(d))
        clip[name] = check_media_result(r, first_media_file(d, (".mp4", ".mkv", ".webm")))
        pace(0.3)
    d = clean_dir("clip_ytdlp")
    r = run_cmd([YT_DLP, "-f", "bestvideo[height<=360][ext=mp4]+bestaudio[ext=m4a]", "--merge-output-format", "mp4", "--download-sections", "*00:10-00:25", "--no-warnings", "-o", "c.%(ext)s", f"https://www.youtube.com/watch?v={VID_MAIN}"], timeout=120, cwd=str(d))
    clip["yt-dlp"] = check_media_result(r, first_media_file(d, (".mp4", ".mkv", ".webm")))
    res["section_clip_15s"] = clip
    pace(0.4)

    # 5.8 Weak-PC preset (verify AV1 is avoided at 720p)
    wpc = {}
    for name, exe in [("mhb", MHB), ("mh", MH)]:
        d = clean_dir(f"wpc_{name}")
        r = run_cmd([exe, "download", VID_MAIN, "--weak-pc", "-f", "bestvideo[height<=720]+bestaudio", "-o", "w.%(ext)s"], timeout=120, cwd=str(d))
        wpc[name] = check_media_result(r, first_media_file(d, (".mp4", ".mkv", ".webm")))
        pace(0.3)
    res["weak_pc"] = wpc
    pace(0.4)

    # 5.9 Subtitles (VTT + SRT + JSON3)
    subs = {}
    for name, exe in [("mhb", MHB), ("mh", MH)]:
        d = clean_dir(f"subs_{name}")
        r_vtt = run_cmd([exe, "download", VID_MAIN, "--skip-download", "--write-subs", "--write-auto-subs", "--sub-langs", "en", "--sub-format", "vtt", "-o", "s.%(ext)s"], timeout=60, cwd=str(d))
        r_srt = run_cmd([exe, "download", VID_MAIN, "--skip-download", "--write-subs", "--write-auto-subs", "--sub-langs", "en", "--sub-format", "srt", "-o", "s.%(ext)s"], timeout=60, cwd=str(d))
        r_j3 = run_cmd([exe, "download", VID_MAIN, "--skip-download", "--write-subs", "--write-auto-subs", "--sub-langs", "en", "--sub-format", "json3", "-o", "s.%(ext)s"], timeout=60, cwd=str(d))
        vtts = list(d.glob("*.vtt"))
        srts = list(d.glob("*.srt"))
        j3s = list(d.glob("*.json3"))
        subs[name] = {
            "vtt_rc": r_vtt["rc"], "vtt_files": len(vtts), "vtt_has_cue": any("-->" in p.read_text(encoding="utf-8", errors="replace") for p in vtts),
            "srt_rc": r_srt["rc"], "srt_files": len(srts), "srt_has_cue": any("-->" in p.read_text(encoding="utf-8", errors="replace") for p in srts),
            "json3_rc": r_j3["rc"], "json3_files": len(j3s), "json3_bytes": sum(p.stat().st_size for p in j3s),
        }
        pace(0.3)
    res["subtitles"] = subs

    # 5.10 Embed subs + embed chapters + sidecars
    side = {}
    for name, exe in [("mhb", MHB), ("mh", MH)]:
        d = clean_dir(f"side_{name}")
        r = run_cmd([
            exe, "download", VID_MAIN,
            "-f", "bestvideo[height<=360][ext=mp4]+bestaudio[ext=m4a]",
            "--merge-format", "mp4",
            "--write-subs", "--write-auto-subs", "--sub-langs", "en", "--sub-format", "vtt",
            "--embed-subs", "--embed-chapters",
            "--write-info-json", "--write-thumbnail", "--write-description",
            "-o", "full.%(ext)s",
        ], timeout=120, cwd=str(d))
        files = sorted(p.name for p in d.iterdir() if p.is_file())
        side[name] = {
            **check_media_result(r, d / "full.mp4"),
            "has_info_json": any(f.endswith(".info.json") for f in files),
            "has_description": any(f.endswith(".description") for f in files),
            "has_thumbnail": any(f.endswith((".jpg", ".webp", ".png")) for f in files),
            "files": files,
        }
        pace(0.3)
    res["embed_and_sidecars"] = side

    # 5.11 Archive rerun skip (VID_MAIN; playlist item #1 in PLAYLIST_URL is 24h long!) + playlist-items simulate
    arch = {}
    for name, exe in [("mhb", MHB), ("mh", MH)]:
        d = clean_dir(f"arch_{name}")
        arch_file = d / "archive.txt"
        r1 = run_cmd([exe, "download", VID_MAIN, "-f", "bestaudio[ext=m4a]", "--download-archive", "archive.txt", "-o", "%(id)s.%(ext)s"], timeout=90, cwd=str(d))
        r2 = run_cmd([exe, "download", VID_MAIN, "-f", "bestaudio[ext=m4a]", "--download-archive", "archive.txt", "-o", "%(id)s.%(ext)s"], timeout=45, cwd=str(d))
        rp = run_cmd([exe, "download", PLAYLIST_URL, "--playlist-items", "1-2", "--simulate", "--json"], timeout=45, cwd=str(d))
        arch[name] = {
            "run1_rc": r1["rc"], "run1_ms": r1["elapsed_ms"],
            "run2_rc": r2["rc"], "run2_ms": r2["elapsed_ms"],
            "archive_lines": len(arch_file.read_text(encoding="utf-8", errors="replace").splitlines()) if arch_file.exists() else 0,
            "skipped_fast": r2["rc"] == 0 and r2["elapsed_ms"] < r1["elapsed_ms"] * 0.5,
            "playlist_items_sim_rc": rp["rc"],
            "playlist_items_sim_ms": rp["elapsed_ms"],
        }
        pace(0.3)
    res["playlist_archive_skip"] = arch

    return res


def suite_reliability() -> dict[str, Any]:
    print("[6/6] Reliability: resume after corruption, Blood/Rust unit test suites...")
    res: dict[str, Any] = {}

    # Mid-download kill + resume on 720p VID_MAIN (213s; smaller than BBB 634s)
    resume = {}
    for name, exe in [("mhb", MHB), ("mh", MH)]:
        d = clean_dir(f"resume_{name}")
        target = d / "res.mp4"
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
        # Resume to completion without rate limit
        r2 = run_cmd([exe, "download", VID_MAIN, "-f", "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]", "--merge-format", "mp4", "-o", "res.%(ext)s"], timeout=150, cwd=str(d))
        resume[name] = {
            "saw_part_files_after_kill": part_files,
            **check_media_result(r2, target),
        }
        pace(0.4)
    res["interrupt_resume"] = resume

    # Corrupted .part.meta recovery test
    corrupt = {}
    for name, exe in [("mhb", MHB), ("mh", MH)]:
        d = clean_dir(f"corrupt_{name}")
        (d / "c.m4a.part").write_bytes(b"GARBAGE" * 100)
        (d / "c.m4a.part.meta").write_text("NOT_VALID_META_v999\n", encoding="utf-8")
        r = run_cmd([exe, "download", VID_MAIN, "-f", "bestaudio[ext=m4a]", "-o", "c.%(ext)s"], timeout=90, cwd=str(d))
        corrupt[name] = check_media_result(r, first_media_file(d, (".m4a", ".mp4")))
        pace(0.3)
    res["corrupt_part_recovery"] = corrupt

    # Native unit test suites
    bt = run_cmd([r"C:\Users\Mark\AppData\Local\Programs\Blood\bin\blood.exe", "test"], timeout=120, cwd=str(REPO_ROOT))
    res["blood_unit_tests"] = {"rc": bt["rc"], "elapsed_ms": bt["elapsed_ms"], "summary": bt["stdout"].strip().splitlines()[-1] if bt["stdout"].strip() else ""}

    return res


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    t_all = time.perf_counter()
    results = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "env": {
            "mhb": MHB,
            "mh": MH,
            "yt_dlp": YT_DLP,
            "ffprobe": FFPROBE,
        },
        "binary_and_startup": suite_binary_and_startup(),
        "security_and_offline": suite_security_and_offline(),
        "extraction": suite_extraction(),
        "search_and_browse": suite_search_and_browse(),
        "downloads": suite_downloads(),
        "reliability": suite_reliability(),
        "total_wall_s": round(time.perf_counter() - t_all, 1),
    }
    out_json = OUT_DIR / "results.json"
    out_json.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nDONE in {results['total_wall_s']}s -> {out_json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
