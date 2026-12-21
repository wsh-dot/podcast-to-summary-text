#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Audio/video transcription and timeline podcast report generator.

Default behavior:
  1. Split audio into 3-minute ASR windows.
  2. Transcribe each window with the configured ASR provider.
  3. Save a timestamp-window transcript when --save-transcript is set.
  4. Pipeline proofreading -> summary per batch, proofread inline, or reuse calibrated input.
  5. Generate batches with bounded LLM concurrency, or export IDE prompts for manual summary.
  6. Validate that every transcript window has exactly one report section.
  7. For API-driven timeline runs, attempt an offline visual brief after Markdown publication.
"""

import argparse
import base64
import hashlib
import json
import math
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from email.utils import parsedate_to_datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
_added_scripts_path = _SCRIPTS_DIR not in sys.path
if _added_scripts_path:
    sys.path.insert(0, _SCRIPTS_DIR)
try:
    from evidence_checks import contradiction_issues, proofreading_issues
    from pipeline_cache import DISABLED, PipelineCache, atomic_text, digest
    import global_summary
    import interview
    from timeline_text import core_table_rows, parse_markdown_table_row, split_report_sections
    from term_review import review_terms
    from visual_generation import generate_api_visual_brief
    from visual_manual import (
        export_visual_prompts,
        prepare_visual_synthesis,
        render_manual_visual_brief,
    )
    from visual_frames import extract_representative_frames
    from visual_reader import VisualStageError, render_visual_brief
finally:
    if _added_scripts_path:
        sys.path.remove(_SCRIPTS_DIR)


# ============================================================
# Configuration
# ============================================================

DEFAULT_BASE_URL = "https://token-plan-sgp.xiaomimimo.com/v1"
DEFAULT_ASR_MODEL = "mimo-v2.5-asr"
DEFAULT_LLM_MODEL = "mimo-v2.5-pro"
STEPFUN_BASE_URL = "https://api.stepfun.com/v1"
STEPFUN_PLAN_BASE_URL = "https://api.stepfun.com/step_plan/v1"

ASR_PROVIDER_DEFAULTS = {
    "mimo": {
        "base_url": DEFAULT_BASE_URL,
        "model": DEFAULT_ASR_MODEL,
        "api_envs": ("MIMO_API_KEY",),
    },
    "aliyun-qwen": {
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen3-asr-flash",
        "api_envs": ("DASHSCOPE_API_KEY", "ALIYUN_API_KEY"),
    },
    "aliyun-funasr-flash": {
        "base_url": "https://dashscope.aliyuncs.com/api/v1",
        "model": "fun-asr-flash-2026-06-15",
        "api_envs": ("DASHSCOPE_API_KEY", "ALIYUN_API_KEY"),
    },
    "stepfun": {
        "base_url": STEPFUN_BASE_URL,
        "plan_base_url": STEPFUN_PLAN_BASE_URL,
        "model": "stepaudio-2.5-asr",
        "api_envs": ("STEPFUN_API_KEY", "STEP_API_KEY"),
    },
    "tencent": {
        "engine_model_type": "16k_zh",
        "region": "ap-guangzhou",
        "secret_id_envs": ("TENCENTCLOUD_SECRET_ID", "TENCENT_SECRET_ID"),
        "secret_key_envs": ("TENCENTCLOUD_SECRET_KEY", "TENCENT_SECRET_KEY"),
    },
}

LLM_PROVIDER_DEFAULTS = {
    "mimo": {
        "base_url": DEFAULT_BASE_URL,
        "model": DEFAULT_LLM_MODEL,
        "api_envs": ("MIMO_API_KEY",),
    },
    "aliyun": {
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-plus",
        "api_envs": ("DASHSCOPE_API_KEY", "ALIYUN_API_KEY"),
    },
    "tencent": {
        "base_url": "https://api.hunyuan.cloud.tencent.com/v1",
        "model": "hunyuan-turbos-latest",
        "api_envs": ("HUNYUAN_API_KEY", "TENCENT_HUNYUAN_API_KEY"),
    },
    "zhipu": {
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "model": "glm-5.2",
        "api_envs": ("ZAI_API_KEY", "ZHIPUAI_API_KEY", "BIGMODEL_API_KEY"),
    },
    "kimi": {
        "base_url": "https://api.moonshot.ai/v1",
        "model": "kimi-k2.6",
        "api_envs": ("MOONSHOT_API_KEY", "KIMI_API_KEY"),
    },
    "minimax": {
        "base_url": "https://api.minimax.io/v1",
        "model": "MiniMax-M3",
        "api_envs": ("MINIMAX_API_KEY",),
    },
    "openai-compatible": {
        "base_url": "",
        "model": "",
        "api_envs": ("LLM_API_KEY",),
    },
}

DEFAULT_SEGMENT_MINUTES = 3
DEFAULT_TIMELINE_BATCH_SIZE = 6
DEFAULT_PROOFREAD_BATCH_SIZE = 6
DEFAULT_PROOFREAD_MIN_RATIO = 0.55
DEFAULT_LLM_CONCURRENCY = 2
CREDENTIAL_STORE_ENV = "MIMO_PODCAST_CREDENTIALS_FILE"
CREDENTIAL_STORE_NAME = "asr-credentials.json"

BBDOWN_VERSION = "1.6.3"
BBDOWN_RELEASE_BASE_URL = "https://github.com/nilaoda/BBDown/releases/download"
BBDOWN_MAX_DOWNLOAD_BYTES = 32 * 1024 * 1024
BBDOWN_DOWNLOAD_TIMEOUT = 60
BBDOWN_ASSETS = {
    "win-x64": {
        "platform": "win-x64",
        "asset": "BBDown_1.6.3_20240814_win-x64.zip",
        "sha256": "40f1e2af0d4e74df765c6f93d2e931f9bea201d5168d0bc62dc35a54b7e0ec02",
        "binary": "BBDown.exe",
    },
    "win-arm64": {
        "platform": "win-arm64",
        "asset": "BBDown_1.6.3_20240814_win-arm64.zip",
        "sha256": "da8fc9cbf1031f4c4ca97af82d98bbfd1bbc55bd8ea49602da8d3d1613c190ff",
        "binary": "BBDown.exe",
    },
    "linux-x64": {
        "platform": "linux-x64",
        "asset": "BBDown_1.6.3_20240814_linux-x64.zip",
        "sha256": "ec233b7d8d40b1cc4447dac05be343f53a757dc605743a8808abaa8e97e5d10e",
        "binary": "BBDown",
    },
    "linux-arm64": {
        "platform": "linux-arm64",
        "asset": "BBDown_1.6.3_20240814_linux-arm64.zip",
        "sha256": "f58e0a18df1a589375428a0af27ea61f5ce96ffaf67d115f335d5f9bee9a34dc",
        "binary": "BBDown",
    },
    "osx-x64": {
        "platform": "osx-x64",
        "asset": "BBDown_1.6.3_20240814_osx-x64.zip",
        "sha256": "262c15ca7890898560d00e5ffd5ada1864fbd9d0d58ac4ee492c9f3e73f3ae5f",
        "binary": "BBDown",
    },
    "osx-arm64": {
        "platform": "osx-arm64",
        "asset": "BBDown_1.6.3_20240814_osx-arm64.zip",
        "sha256": "4df84014d818bd6dff2b365b847645340e8955c4450fe965688f41af89a38baa",
        "binary": "BBDown",
    },
}

LLM_MAX_TOKENS_STANDARD = 4096
LLM_MAX_TOKENS_PROOFREAD_BATCH = 8192
LLM_MAX_TOKENS_TIMELINE_BATCH = 8192

MAX_RETRIES = 3
RETRY_BASE_DELAY = 2
ASR_RATE_LIMIT_RETRIES = 8
ASR_RATE_LIMIT_BASE_DELAY = 15
ASR_RATE_LIMIT_MAX_DELAY = 120
ASR_CHECKPOINT_VERSION = 2


class ASRContentBlockedError(RuntimeError):
    pass


class ASRTransportError(RuntimeError):
    pass

AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac"}
VIDEO_EXTENSIONS = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".flv"}
BILIBILI_AUDIO_EXTENSIONS = AUDIO_EXTENSIONS | {".m4s"}
BILIBILI_MEDIA_EXTENSIONS = BILIBILI_AUDIO_EXTENSIONS | VIDEO_EXTENSIONS

WINDOW_RE = re.compile(r"^\[(\d{2}:\d{2}-\d{2}:\d{2})\]\s*$", re.MULTILINE)
SECTION_HEADING_RE = re.compile(r"^##\s+(\d{2}:\d{2}-\d{2}:\d{2})\b", re.MULTILINE)


# ============================================================
# Formatting helpers
# ============================================================

def positive_int(value):
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be an integer") from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be greater than 0")
    return parsed


def positive_float(value):
    try:
        parsed = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a number") from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be greater than 0")
    return parsed


def select_proofread_mode(requested_mode, no_proofread, transcript_path):
    """Resolve the effective proofreading mode without reprocessing calibrated input."""
    if no_proofread:
        return "skip"
    if requested_mode:
        return requested_mode
    if transcript_path and Path(transcript_path).stem.endswith(("_校对", "_calibrated")):
        return "skip"
    return "separate"


def ordered_parallel_map(worker, items, max_workers):
    """Run independent jobs with bounded concurrency and preserve input order."""
    items = list(items)
    if not items:
        return []
    if max_workers <= 1:
        return [worker(item) for item in items]

    results = [None] * len(items)
    worker_count = min(max_workers, len(items))
    with ThreadPoolExecutor(max_workers=worker_count) as pool:
        futures = {
            pool.submit(worker, item): index
            for index, item in enumerate(items)
        }
        for future in as_completed(futures):
            results[futures[future]] = future.result()
    return results


def format_timecode(seconds, round_up=False):
    """Format elapsed audio time as HH:MM for podcast section anchors."""
    seconds = max(0, float(seconds or 0))
    total_minutes = int(math.ceil(seconds / 60.0)) if round_up else int(seconds // 60)
    hours = total_minutes // 60
    minutes = total_minutes % 60
    return f"{hours:02d}:{minutes:02d}"


def format_duration(seconds):
    if seconds is None:
        return None
    total_minutes = max(1, int(math.ceil(float(seconds) / 60.0)))
    hours = total_minutes // 60
    minutes = total_minutes % 60
    if hours and minutes:
        return f"约 {hours} 小时 {minutes} 分钟"
    if hours:
        return f"约 {hours} 小时"
    return f"约 {minutes} 分钟"


def time_window_for_chunk(index, segment_minutes, duration_seconds=None):
    segment_seconds = segment_minutes * 60
    start_seconds = index * segment_seconds
    end_seconds = start_seconds + segment_seconds
    if duration_seconds is not None:
        end_seconds = min(end_seconds, float(duration_seconds))
        if end_seconds <= start_seconds:
            end_seconds = start_seconds + segment_seconds
    return (
        format_timecode(start_seconds),
        format_timecode(end_seconds, round_up=True),
    )


def safe_stem(value, default="podcast"):
    invalid = '<>:"/\\|?*'
    cleaned = "".join("_" if char in invalid else char for char in (value or "").strip())
    cleaned = "_".join(cleaned.split())
    return cleaned[:80] or default


def strip_known_suffixes(stem):
    for suffix in ("_转写", "_术语预校", "_校对", "_transcript", "_calibrated", "_报告", "_深度报告", "_逐窗口深度解读"):
        if stem.endswith(suffix):
            return stem[: -len(suffix)]
    return stem


def chunk_list(items, size):
    for start in range(0, len(items), size):
        yield items[start:start + size]


def is_url(value):
    return isinstance(value, str) and value.startswith(("http://", "https://"))


def is_bilibili_url(url):
    if not is_url(url):
        return False
    hostname = (urlparse(url).hostname or "").lower().rstrip(".")
    return (
        hostname == "bilibili.com"
        or hostname.endswith(".bilibili.com")
        or hostname == "b23.tv"
        or hostname.endswith(".b23.tv")
    )


def extract_bilibili_bvid(url):
    match = re.search(r"BV[0-9A-Za-z]+", url or "")
    return match.group(0) if match else None


# ============================================================
# Media helpers
# ============================================================

def _audio_tool(name):
    """Prefer a configured FFmpeg installation, including its matching ffprobe."""
    configured = os.environ.get("FFMPEG_EXE")
    if configured:
        binary = Path(configured)
        if name == "ffmpeg":
            return str(binary)
        sibling = binary.with_name("ffprobe.exe" if binary.suffix.lower() == ".exe" else "ffprobe")
        if sibling.is_file():
            return str(sibling)
    return name + ".exe" if os.name == "nt" else name


def get_audio_duration(audio_path):
    result = subprocess.run(
        [
            _audio_tool("ffprobe"), "-v", "error", "-show_entries", "format=duration",
            "-of", "csv=p=0", str(audio_path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        print(f"警告: 无法获取音频时长: {result.stderr}")
        return None
    try:
        return float(result.stdout.strip())
    except ValueError:
        return None


def check_ffmpeg():
    return all(shutil.which(_audio_tool(name)) for name in ("ffmpeg", "ffprobe"))


def check_yt_dlp():
    return shutil.which("yt-dlp") is not None


def bbdown_asset_for_platform(system_name=None, machine=None):
    system_key = (system_name or platform.system()).strip().lower()
    machine_key = (machine or platform.machine()).strip().lower()

    if machine_key in {"amd64", "x86_64", "x64"}:
        architecture = "x64"
    elif machine_key in {"arm64", "aarch64"}:
        architecture = "arm64"
    else:
        architecture = machine_key

    system_prefix = {
        "windows": "win",
        "linux": "linux",
        "darwin": "osx",
    }.get(system_key)
    platform_key = f"{system_prefix}-{architecture}" if system_prefix else ""
    if platform_key not in BBDOWN_ASSETS:
        raise RuntimeError(
            f"当前平台不支持自动安装 BBDown: {system_name or platform.system()} "
            f"{machine or platform.machine()}。请通过 --bbdown-path 或 BBDOWN_PATH 指定可执行文件。"
        )
    return BBDOWN_ASSETS[platform_key]


def default_bbdown_cache_root(system_name=None):
    system_key = (system_name or platform.system()).strip().lower()
    if system_key == "windows":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    elif system_key == "darwin":
        base = Path.home() / "Library" / "Caches"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache"))
    return base / "podcast-to-summary-text" / "bbdown"


def bbdown_cached_executable(cache_root=None, system_name=None, machine=None):
    asset = bbdown_asset_for_platform(system_name, machine)
    root = Path(cache_root) if cache_root else default_bbdown_cache_root(system_name)
    return root / BBDOWN_VERSION / asset["platform"] / asset["binary"]


def install_bbdown(cache_root=None, system_name=None, machine=None, opener=None):
    asset = bbdown_asset_for_platform(system_name, machine)
    executable = bbdown_cached_executable(
        cache_root=cache_root,
        system_name=system_name,
        machine=machine,
    )
    if executable.is_file():
        print(f"复用已缓存 BBDown {BBDOWN_VERSION}: {executable}")
        return executable

    executable.parent.mkdir(parents=True, exist_ok=True)
    download_url = f"{BBDOWN_RELEASE_BASE_URL}/{BBDOWN_VERSION}/{asset['asset']}"
    archive_handle = tempfile.NamedTemporaryFile(
        prefix=f"{asset['asset']}.",
        suffix=".part",
        dir=executable.parent,
        delete=False,
    )
    archive_path = Path(archive_handle.name)
    archive_handle.close()
    binary_handle = tempfile.NamedTemporaryFile(
        prefix=f"{asset['binary']}.",
        suffix=".part",
        dir=executable.parent,
        delete=False,
    )
    binary_path = Path(binary_handle.name)
    binary_handle.close()

    print(f"未找到 BBDown，下载固定版本 {BBDOWN_VERSION}: {asset['asset']}")
    request = Request(download_url, headers={"User-Agent": "podcast-to-summary-text/1"})
    open_url = opener or urlopen
    try:
        try:
            response_context = open_url(request, timeout=BBDOWN_DOWNLOAD_TIMEOUT)
            with response_context as response, archive_path.open("wb") as output:
                declared_size = response.headers.get("Content-Length")
                if declared_size and int(declared_size) > BBDOWN_MAX_DOWNLOAD_BYTES:
                    raise RuntimeError("BBDown 下载超过安全上限 32 MiB。")

                digest = hashlib.sha256()
                downloaded_size = 0
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    downloaded_size += len(chunk)
                    if downloaded_size > BBDOWN_MAX_DOWNLOAD_BYTES:
                        raise RuntimeError("BBDown 下载超过安全上限 32 MiB。")
                    digest.update(chunk)
                    output.write(chunk)
        except RuntimeError:
            raise
        except Exception as exc:
            raise RuntimeError(f"BBDown 下载失败: {exc}") from exc

        actual_hash = digest.hexdigest()
        if actual_hash.lower() != asset["sha256"].lower():
            raise RuntimeError(
                "BBDown ZIP SHA-256 校验失败: "
                f"expected {asset['sha256']}, got {actual_hash}"
            )

        try:
            with zipfile.ZipFile(archive_path) as archive:
                if asset["binary"] not in archive.namelist():
                    raise RuntimeError(
                        f"BBDown ZIP 根目录缺少预期可执行文件: {asset['binary']}"
                    )
                with archive.open(asset["binary"]) as source, binary_path.open("wb") as target:
                    shutil.copyfileobj(source, target)
        except RuntimeError:
            raise
        except zipfile.BadZipFile as exc:
            raise RuntimeError(f"BBDown ZIP 文件损坏: {exc}") from exc

        if (system_name or platform.system()).strip().lower() != "windows":
            os.chmod(binary_path, 0o755)
        os.replace(binary_path, executable)
        print(f"BBDown {BBDOWN_VERSION} 已安装并通过 SHA-256 校验: {executable}")
        return executable
    finally:
        archive_path.unlink(missing_ok=True)
        binary_path.unlink(missing_ok=True)


def resolve_bbdown_path(preferred_path=None, auto_install=True, cache_root=None):
    if preferred_path:
        preferred = Path(preferred_path).expanduser()
        if not preferred.is_file():
            raise FileNotFoundError(f"--bbdown-path 指定的文件不存在: {preferred}")
        return str(preferred)

    environment_path = os.environ.get("BBDOWN_PATH", "").strip()
    if environment_path:
        configured = Path(environment_path).expanduser()
        if not configured.is_file():
            raise FileNotFoundError(f"BBDOWN_PATH 指定的文件不存在: {configured}")
        return str(configured)

    executable_names = ["BBDown.exe", "BBDown"] if os.name == "nt" else ["BBDown_Mac", "BBDown"] if sys.platform == "darwin" else ["BBDown"]
    for name in executable_names:
        found = shutil.which(name)
        if found:
            return found

    skill_root = Path(__file__).resolve().parents[1]
    for base_dir in (Path.cwd(), skill_root):
        for name in executable_names:
            candidate = base_dir / "BBDown" / name
            if candidate.is_file():
                return str(candidate)

    cached = bbdown_cached_executable(cache_root=cache_root)
    if cached.is_file():
        return str(cached)
    if auto_install:
        return str(install_bbdown(cache_root=cache_root))

    raise FileNotFoundError(
        "未找到 BBDown，且自动安装已关闭。请安装 BBDown，或通过 "
        "--bbdown-path / BBDOWN_PATH 指定可执行文件。"
    )


def resolve_bilibili_cookie(args):
    if getattr(args, "bilibili_cookie", None):
        return args.bilibili_cookie.strip()
    cookie_file = getattr(args, "bilibili_cookie_file", None)
    if cookie_file:
        path = Path(cookie_file).expanduser()
        if not path.exists():
            raise FileNotFoundError(f"B站 cookie 文件不存在: {path}")
        return path.read_text(encoding="utf-8").strip()
    return ""


def chunk_audio(audio_path, temp_dir, segment_minutes=DEFAULT_SEGMENT_MINUTES):
    segment_seconds = segment_minutes * 60
    chunk_pattern = str(temp_dir / "chunk_%03d.mp3")

    result = subprocess.run(
        [
            _audio_tool("ffmpeg"), "-y", "-i", str(audio_path),
            "-f", "segment", "-segment_time", str(segment_seconds),
            "-c", "copy", chunk_pattern,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )

    if result.returncode != 0:
        print("copy 模式失败，尝试重新编码...")
        result = subprocess.run(
            [
                _audio_tool("ffmpeg"), "-y", "-i", str(audio_path),
                "-f", "segment", "-segment_time", str(segment_seconds),
                "-c:a", "libmp3lame", "-q:a", "2", chunk_pattern,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if result.returncode != 0:
            raise RuntimeError(f"ffmpeg 分片失败: {result.stderr}")

    chunks = sorted(temp_dir.glob("chunk_*.mp3"))
    if not chunks:
        raise RuntimeError("ffmpeg 未生成任何音频分片")
    return chunks


def extract_audio_from_video(video_path, output_path):
    result = subprocess.run(
        [
            _audio_tool("ffmpeg"), "-y", "-i", str(video_path),
            "-vn", "-acodec", "libmp3lame", "-q:a", "2", str(output_path),
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"从视频提取音频失败: {result.stderr}")
    return output_path


SILENT_WINDOW_TEXT = "本窗口无有效语音，音轨低于可用响度阈值"


def is_effectively_silent(audio_path, max_volume_threshold_db=-55.0):
    """Skip only a confirmed low peak. An inconclusive probe must not discard audio."""
    try:
        result = subprocess.run(
            [
                _audio_tool("ffmpeg"), "-nostdin", "-hide_banner", "-nostats", "-i", str(audio_path),
                "-af", "volumedetect", "-f", "null", os.devnull,
            ],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    if result.returncode != 0:
        return False
    match = re.search(r"max_volume:\s*(-inf|[-+]?\d+(?:\.\d+)?)\s*dB", result.stderr)
    return bool(match and float(match.group(1)) < max_volume_threshold_db)


def download_audio(url, output_dir, cookie=None, cookies_file=None, cookies_from_browser=None):
    output_template = str(output_dir / "downloaded.%(ext)s")
    command = [
        "yt-dlp", "-x", "--audio-format", "mp3", "--audio-quality", "0",
        "--retries", "10", "--fragment-retries", "10", "--socket-timeout", "30",
        "-o", output_template,
    ]
    if cookie:
        command.extend(["--add-headers", f"Cookie:{cookie}"])
    if cookies_file:
        command.extend(["--cookies", str(cookies_file)])
    if cookies_from_browser:
        command.extend(["--cookies-from-browser", str(cookies_from_browser)])
    command.append(url)

    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"yt-dlp 下载失败: {result.stderr}")

    downloaded = list(output_dir.glob("downloaded.*"))
    if not downloaded:
        raise FileNotFoundError("下载完成但未找到音频文件")
    return downloaded[0]


def download_bilibili_audio(
    url,
    output_dir,
    bbdown_path=None,
    cookie=None,
    timeout=300,
    auto_install=True,
):
    executable = resolve_bbdown_path(bbdown_path, auto_install=auto_install)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    command = [executable, url, "--audio-only", "-F", "downloaded"]
    if cookie:
        command.extend(["-c", cookie])

    print(f"使用 BBDown 下载 B站音频: {Path(executable).name}")
    result = subprocess.run(
        command,
        cwd=output_dir,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    if result.returncode != 0:
        details = "\n".join(part for part in (result.stderr, result.stdout) if part)
        raise RuntimeError(f"BBDown 下载失败: {details}")

    downloaded = [
        path for path in output_dir.rglob("*")
        if path.is_file() and path.suffix.lower() in BILIBILI_MEDIA_EXTENSIONS
    ]
    if not downloaded:
        raise FileNotFoundError("BBDown 下载完成但未找到音视频文件")
    return max(downloaded, key=lambda path: path.stat().st_mtime)


def download_bilibili_video(
    url,
    output_dir,
    bbdown_path=None,
    cookie=None,
    timeout=300,
    auto_install=True,
):
    executable = resolve_bbdown_path(bbdown_path, auto_install=auto_install)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    command = [
        executable,
        url,
        "--video-only",
        "--video-ascending",
        "-F",
        "visual",
    ]
    if cookie:
        command.extend(["-c", cookie])
    result = subprocess.run(
        command,
        cwd=output_dir,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    if result.returncode != 0:
        details = "\n".join(part for part in (result.stderr, result.stdout) if part)
        raise RuntimeError(f"BBDown visual download failed: {details}")
    downloaded = [
        path for path in output_dir.rglob("*")
        if path.is_file() and path.suffix.lower() in VIDEO_EXTENSIONS
    ]
    if not downloaded:
        raise FileNotFoundError("BBDown visual download produced no video file")
    return max(downloaded, key=lambda path: path.stat().st_mtime)


def download_remote_video(url, output_dir, cookies_file=None, cookies_from_browser=None):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    command = [
        "yt-dlp",
        "--no-playlist",
        "-f",
        "bestvideo[height<=720]/best[height<=720]",
        "-o",
        str(output_dir / "visual.%(ext)s"),
    ]
    if cookies_file:
        command.extend(["--cookies", str(cookies_file)])
    if cookies_from_browser:
        command.extend(["--cookies-from-browser", str(cookies_from_browser)])
    command.append(url)
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"yt-dlp visual download failed: {result.stderr}")
    downloaded = [
        path for path in output_dir.glob("visual.*")
        if path.is_file() and path.suffix.lower() in VIDEO_EXTENSIONS
    ]
    if not downloaded:
        raise FileNotFoundError("yt-dlp visual download produced no video file")
    return downloaded[0]


# ============================================================
# Provider adapters
# ============================================================

def load_openai_client(api_key, base_url, **options):
    try:
        from openai import OpenAI
    except ImportError:
        print("错误: 需要安装 openai SDK。请运行: pip install openai")
        sys.exit(1)
    return OpenAI(api_key=api_key, base_url=base_url, **options)


class BaseASRProvider:
    name = "base"

    def transcribe_chunk(self, chunk_path):
        raise NotImplementedError


class MiMoASRProvider(BaseASRProvider):
    name = "mimo"

    def __init__(self, api_key, base_url, model):
        self.base_url = base_url.rstrip("/")
        self.client = load_openai_client(api_key, base_url, max_retries=0)
        self.model = model

    def transcribe_chunk(self, chunk_path):
        with open(chunk_path, "rb") as f:
            audio_b64 = base64.b64encode(f.read()).decode()

        response = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_audio",
                            "input_audio": {
                                "data": f"data:audio/mpeg;base64,{audio_b64}",
                            },
                        }
                    ],
                }
            ],
            extra_body={"asr_options": {"language": "auto"}},
        )
        return response.choices[0].message.content or ""


class AliyunQwenASRProvider(BaseASRProvider):
    name = "aliyun-qwen"

    def __init__(self, api_key, base_url, model):
        self.base_url = base_url.rstrip("/")
        self.client = load_openai_client(api_key, base_url, max_retries=0)
        self.model = model

    def transcribe_chunk(self, chunk_path):
        with open(chunk_path, "rb") as f:
            audio_b64 = base64.b64encode(f.read()).decode()

        response = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_audio",
                            "input_audio": {
                                "data": f"data:audio/mpeg;base64,{audio_b64}",
                                "format": "mp3",
                            },
                        }
                    ],
                }
            ],
        )
        return response.choices[0].message.content or ""


class AliyunFunASRFlashProvider(BaseASRProvider):
    """DashScope native HTTP adapter for synchronous Fun-ASR-Flash models."""

    name = "aliyun-funasr-flash"
    endpoint_suffix = "/services/aigc/multimodal-generation/generation"

    def __init__(self, api_key, base_url, model, timeout=120, opener=urlopen):
        self.api_key = api_key
        normalized_base_url = base_url.rstrip("/")
        self.endpoint = (
            normalized_base_url
            if normalized_base_url.endswith(self.endpoint_suffix)
            else f"{normalized_base_url}{self.endpoint_suffix}"
        )
        self.model = model
        self.timeout = timeout
        self.opener = opener

    def _error_detail(self, error):
        # Never log a raw response, a reflected API key or a base64 audio payload.
        try:
            payload = json.loads(error.read(8192).decode("utf-8", errors="replace"))
        except (ValueError, OSError):
            return ""
        if not isinstance(payload, dict):
            return ""
        parts = [payload.get(key) for key in ("code", "message")]
        detail = " ".join(str(part) for part in parts if isinstance(part, (str, int)))
        if self.api_key:
            detail = detail.replace(self.api_key, "[redacted]")
        detail = re.sub(r"(?i)\b(?:bearer\s+|sk-|tp-)\S+", "[redacted]", detail)
        detail = re.sub(r"(?i)data:audio/\S+|[A-Za-z0-9+/=]{80,}", "[redacted]", detail)
        return " ".join(detail.split())[:400]

    def transcribe_chunk(self, chunk_path):
        audio_b64 = base64.b64encode(Path(chunk_path).read_bytes()).decode("ascii")
        payload = {
            "model": self.model,
            "input": {
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "input_audio",
                                "input_audio": {
                                    "data": f"data:audio/mpeg;base64,{audio_b64}",
                                },
                            }
                        ],
                    }
                ]
            },
            "parameters": {"format": "mp3"},
        }
        request = Request(
            self.endpoint,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "X-DashScope-SSE": "disable",
            },
            method="POST",
        )
        try:
            with self.opener(request, timeout=self.timeout) as response:
                result = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            detail = self._error_detail(exc)
            if detail:
                exc.msg = f"{exc.reason}: {detail}"
            raise
        text = result.get("output", {}).get("text")
        if not isinstance(text, str):
            request_id = result.get("request_id", "unknown")
            raise RuntimeError(
                f"Fun-ASR-Flash 响应缺少 output.text（request_id: {request_id}）"
            )
        return text


class StepFunSSEASRProvider(BaseASRProvider):
    """StepFun HTTP + SSE adapter for standard and Step Plan ASR paths."""

    name = "stepfun"

    def __init__(
        self,
        api_key,
        base_url,
        model,
        language=None,
        timeout=120,
        opener=urlopen,
    ):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.language = language
        self.timeout = timeout
        self.opener = opener

    def transcribe_chunk(self, chunk_path):
        audio_b64 = base64.b64encode(Path(chunk_path).read_bytes()).decode("ascii")
        transcription = {
            "model": self.model,
            "enable_itn": True,
        }
        if self.language:
            transcription["language"] = self.language
        payload = {
            "audio": {
                "data": audio_b64,
                "input": {
                    "transcription": transcription,
                    "format": {"type": "mp3"},
                },
            }
        }
        request = Request(
            f"{self.base_url}/audio/asr/sse",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "Accept": "text/event-stream",
            },
            method="POST",
        )

        deltas = []
        done_text = ""
        seen_done = False
        with self.opener(request, timeout=self.timeout) as response:
            for raw_line in response:
                line = raw_line.decode("utf-8").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if not data or data == "[DONE]":
                    continue
                event = json.loads(data)
                event_type = event.get("type")
                if event_type == "transcript.text.delta":
                    deltas.append(event.get("delta") or "")
                elif event_type == "transcript.text.done":
                    seen_done = True
                    done_text = event.get("text") or ""
                elif event_type == "error":
                    raise RuntimeError(event.get("message") or "StepFun ASR 返回未知错误")

        if not seen_done:
            raise RuntimeError("StepFun ASR SSE 在 transcript.text.done 事件前结束")
        return done_text or "".join(deltas)


class TencentRecordingASRProvider(BaseASRProvider):
    name = "tencent"

    def __init__(
        self,
        secret_id,
        secret_key,
        region="ap-guangzhou",
        engine_model_type="16k_zh",
        res_text_format=0,
        poll_interval=3,
        max_polls=120,
    ):
        try:
            from tencentcloud.common import credential
            from tencentcloud.common.profile.client_profile import ClientProfile
            from tencentcloud.common.profile.http_profile import HttpProfile
            from tencentcloud.asr.v20190614 import asr_client, models
        except ImportError:
            print("错误: 使用腾讯 ASR 需要安装腾讯云 SDK。请运行: pip install tencentcloud-sdk-python")
            sys.exit(1)

        self.models = models
        self.region = region
        self.engine_model_type = engine_model_type
        self.res_text_format = res_text_format
        self.poll_interval = poll_interval
        self.max_polls = max_polls

        cred = credential.Credential(secret_id, secret_key)
        http_profile = HttpProfile()
        http_profile.endpoint = "asr.tencentcloudapi.com"
        client_profile = ClientProfile()
        client_profile.httpProfile = http_profile
        self.client = asr_client.AsrClient(cred, region, client_profile)

    @staticmethod
    def _payload(response):
        return json.loads(response.to_json_string())

    @staticmethod
    def _extract_text(data):
        result = data.get("Result")
        if result:
            return result
        details = data.get("ResultDetail") or []
        parts = []
        for item in details:
            if isinstance(item, dict):
                text = item.get("FinalSentence") or item.get("SliceSentence") or item.get("Words")
                if text:
                    parts.append(str(text))
        return "\n".join(parts)

    def transcribe_chunk(self, chunk_path):
        with open(chunk_path, "rb") as f:
            audio_b64 = base64.b64encode(f.read()).decode()

        create_req = self.models.CreateRecTaskRequest()
        create_req.from_json_string(json.dumps({
            "EngineModelType": self.engine_model_type,
            "ChannelNum": 1,
            "ResTextFormat": self.res_text_format,
            "SourceType": 1,
            "Data": audio_b64,
        }))
        create_payload = self._payload(self.client.CreateRecTask(create_req))
        task_id = (create_payload.get("Data") or {}).get("TaskId")
        if not task_id:
            raise RuntimeError(f"腾讯 ASR 未返回 TaskId: {create_payload}")

        for _ in range(self.max_polls):
            status_req = self.models.DescribeTaskStatusRequest()
            status_req.from_json_string(json.dumps({"TaskId": task_id}))
            status_payload = self._payload(self.client.DescribeTaskStatus(status_req))
            data = status_payload.get("Data") or {}
            status = data.get("Status")
            status_str = str(data.get("StatusStr") or "").lower()
            if status == 2 or status_str in {"success", "done", "completed"}:
                return self._extract_text(data)
            if status == 3 or status_str in {"failed", "failure", "error"}:
                raise RuntimeError(data.get("ErrorMsg") or f"腾讯 ASR 任务失败: {status_payload}")
            time.sleep(self.poll_interval)

        raise TimeoutError(f"腾讯 ASR 任务超时: {task_id}")


class BaseLLMProvider:
    name = "base"

    def complete(self, messages, max_tokens):
        raise NotImplementedError


class OpenAICompatibleLLMProvider(BaseLLMProvider):
    name = "openai-compatible"

    def __init__(self, api_key, base_url, model, provider_name="openai-compatible"):
        self.base_url = base_url.rstrip("/")
        self.client = load_openai_client(api_key, base_url)
        self.model = model
        self.provider_name = provider_name

    def complete(self, messages, max_tokens):
        response = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            max_tokens=max_tokens,
        )
        return response.choices[0].message.content or ""


def require_value(value, message):
    if not value:
        print(f"错误: {message}")
        sys.exit(1)
    return value


def first_env(env_names):
    for name in env_names:
        value = os.environ.get(name)
        if value:
            return value
    return None


def int_env(name, default):
    value = os.environ.get(name)
    if not value:
        return default
    try:
        return int(value)
    except ValueError:
        return default


def provider_default(defaults, provider, key, fallback=None):
    return defaults.get(provider, {}).get(key, fallback)


def provider_env(defaults, provider, env_key="api_envs"):
    return first_env(provider_default(defaults, provider, env_key, ()))


def credential_store_path():
    """Return the user-local ASR credential store (never a repository path)."""
    override = os.environ.get(CREDENTIAL_STORE_ENV)
    if override:
        return Path(override).expanduser()
    if platform.system() == "Windows":
        root = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
    elif platform.system() == "Darwin":
        root = Path.home() / "Library" / "Application Support"
    else:
        root = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return root / "mimo-podcast-tool" / CREDENTIAL_STORE_NAME


def load_asr_credentials():
    path = credential_store_path()
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}
    providers = payload.get("providers", {})
    return providers if isinstance(providers, dict) else {}


def save_asr_credentials(provider, credentials):
    """Atomically persist credentials only after a successful ASR request."""
    path = credential_store_path()
    providers = load_asr_credentials()
    providers[provider] = {
        key: value
        for key, value in credentials.items()
        if isinstance(value, str) and value
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    payload = {"version": 1, "providers": providers}
    try:
        temp_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        try:
            os.chmod(temp_path, 0o600)
        except OSError:
            pass
        os.replace(temp_path, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    finally:
        if temp_path.exists():
            temp_path.unlink()


def forget_asr_credentials(provider):
    path = credential_store_path()
    providers = load_asr_credentials()
    if provider not in providers:
        return False
    del providers[provider]
    if providers:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        try:
            temp_path.write_text(
                json.dumps({"version": 1, "providers": providers}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            try:
                os.chmod(temp_path, 0o600)
            except OSError:
                pass
            os.replace(temp_path, path)
        finally:
            if temp_path.exists():
                temp_path.unlink()
    else:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
    return True


def _attach_asr_credential_state(provider, provider_name, credentials, used_cache):
    provider._credential_provider = provider_name
    provider._credentials_to_persist = credentials
    provider._credential_source = "cache" if used_cache else "provided"
    return provider


def _http_status(exc):
    """Read structured statuses before interpreting exception names or text."""
    for value in (getattr(exc, "status_code", None),
                  getattr(getattr(exc, "response", None), "status_code", None),
                  getattr(exc, "code", None)):
        if isinstance(value, (int, str)) and re.fullmatch(r"[1-5][0-9]{2}", str(value)):
            return int(value)
    return None


def is_authentication_error(exc):
    status = _http_status(exc)
    if status in (408, 413, 429) or (status and status >= 500):
        return False
    if status in (401, 403):
        return True
    error_code = str(getattr(exc, "code", "") or "").lower()
    message = f"{type(exc).__name__} {error_code} {exc}".lower()
    markers = (
        "unauthorized",
        "invalid api key",
        "invalid_api_key",
        "authenticationerror",
        "authfailure",
        "secretidnotfound",
        "signaturefailure",
        "invalidcredential",
    )
    return any(marker in message for marker in markers)


def persist_successful_asr_credentials(provider):
    if getattr(provider, "_credential_source", None) != "provided":
        return
    save_asr_credentials(
        provider._credential_provider,
        provider._credentials_to_persist,
    )
    print(f"ASR 凭据已保存到本机用户配置，后续新对话将自动复用（provider: {provider._credential_provider}）。")
    provider._credential_source = "cache"


def handle_cached_asr_authentication_error(provider, exc):
    if (
        getattr(provider, "_credential_source", None) == "cache"
        and is_authentication_error(exc)
    ):
        provider_name = provider._credential_provider
        forget_asr_credentials(provider_name)
        print(
            f"错误: 已保存的 {provider_name} ASR 凭据已失效或被拒绝，"
            "本机缓存已删除。请重新提供最新有效的 ASR API Key 后重试。"
        )
        return True
    return False


def handle_asr_authentication_error(provider, exc):
    if not is_authentication_error(exc):
        return False
    if handle_cached_asr_authentication_error(provider, exc):
        return True
    provider_name = getattr(provider, "_credential_provider", "当前 provider")
    print(
        f"错误: 提供的 {provider_name} ASR 凭据无效或被拒绝，"
        "该凭据未保存。请提供最新有效的 ASR API Key 后重试。"
    )
    return True


def create_asr_provider(args):
    provider = args.asr_provider
    cached = load_asr_credentials().get(provider, {})
    if not isinstance(cached, dict):
        cached = {}
    if provider == "mimo":
        provided_key = args.asr_api_key or args.api_key or provider_env(ASR_PROVIDER_DEFAULTS, provider)
        used_cache = not provided_key and bool(cached.get("api_key"))
        api_key = require_value(
            provided_key or cached.get("api_key"),
            "MiMo ASR 需要 --api-key、--asr-api-key、MIMO_API_KEY，或已保存的本机凭据。",
        )
        base_url = args.asr_base_url or args.base_url or provider_default(ASR_PROVIDER_DEFAULTS, provider, "base_url")
        model = args.asr_model or provider_default(ASR_PROVIDER_DEFAULTS, provider, "model")
        if not api_key.startswith("tp-"):
            print("警告: MiMo Token Plan API Key 通常以 'tp-' 开头。")
        return _attach_asr_credential_state(
            MiMoASRProvider(api_key=api_key, base_url=base_url, model=model),
            provider,
            {"api_key": api_key},
            used_cache,
        )

    if provider == "aliyun-qwen":
        provided_key = args.asr_api_key or provider_env(ASR_PROVIDER_DEFAULTS, provider)
        used_cache = not provided_key and bool(cached.get("api_key"))
        api_key = require_value(
            provided_key or cached.get("api_key"),
            "阿里 Qwen ASR 需要 --asr-api-key、环境变量，或已保存的本机凭据。",
        )
        base_url = args.asr_base_url or provider_default(ASR_PROVIDER_DEFAULTS, provider, "base_url")
        model = args.asr_model or provider_default(ASR_PROVIDER_DEFAULTS, provider, "model")
        return _attach_asr_credential_state(
            AliyunQwenASRProvider(api_key=api_key, base_url=base_url, model=model),
            provider,
            {"api_key": api_key},
            used_cache,
        )

    if provider == "aliyun-funasr-flash":
        provided_key = args.asr_api_key or provider_env(ASR_PROVIDER_DEFAULTS, provider)
        used_cache = not provided_key and bool(cached.get("api_key"))
        api_key = require_value(
            provided_key or cached.get("api_key"),
            "阿里 Fun-ASR-Flash 需要 --asr-api-key、环境变量，或已保存的本机凭据。",
        )
        base_url = args.asr_base_url or provider_default(ASR_PROVIDER_DEFAULTS, provider, "base_url")
        model = args.asr_model or provider_default(ASR_PROVIDER_DEFAULTS, provider, "model")
        return _attach_asr_credential_state(
            AliyunFunASRFlashProvider(api_key=api_key, base_url=base_url, model=model),
            provider,
            {"api_key": api_key},
            used_cache,
        )

    if provider == "stepfun":
        provided_key = args.asr_api_key or provider_env(ASR_PROVIDER_DEFAULTS, provider)
        used_cache = not provided_key and bool(cached.get("api_key"))
        api_key = require_value(
            provided_key or cached.get("api_key"),
            "阶跃星辰 ASR 需要 --asr-api-key、环境变量，或已保存的本机凭据。",
        )
        defaults = ASR_PROVIDER_DEFAULTS[provider]
        default_base_url = defaults["plan_base_url"] if args.stepfun_plan else defaults["base_url"]
        return _attach_asr_credential_state(
            StepFunSSEASRProvider(
                api_key=api_key,
                base_url=args.asr_base_url or default_base_url,
                model=args.asr_model or defaults["model"],
                language=args.stepfun_language,
                timeout=args.stepfun_timeout,
            ),
            provider,
            {"api_key": api_key},
            used_cache,
        )

    if provider == "tencent":
        provided_secret_id = args.tencent_secret_id or provider_env(
            ASR_PROVIDER_DEFAULTS, provider, "secret_id_envs"
        )
        provided_secret_key = args.tencent_secret_key or provider_env(
            ASR_PROVIDER_DEFAULTS, provider, "secret_key_envs"
        )
        used_cache = (
            (not provided_secret_id and bool(cached.get("secret_id")))
            or (not provided_secret_key and bool(cached.get("secret_key")))
        )
        secret_id = require_value(
            provided_secret_id or cached.get("secret_id"),
            "腾讯 ASR 需要 SecretId 参数、环境变量，或已保存的本机凭据。",
        )
        secret_key = require_value(
            provided_secret_key or cached.get("secret_key"),
            "腾讯 ASR 需要 SecretKey 参数、环境变量，或已保存的本机凭据。",
        )
        region = args.tencent_region or provider_default(ASR_PROVIDER_DEFAULTS, provider, "region")
        engine_model_type = (
            args.tencent_engine_model_type
            or args.asr_model
            or provider_default(ASR_PROVIDER_DEFAULTS, provider, "engine_model_type")
        )
        return _attach_asr_credential_state(
            TencentRecordingASRProvider(
                secret_id=secret_id,
                secret_key=secret_key,
                region=region,
                engine_model_type=engine_model_type,
                res_text_format=args.tencent_res_text_format,
                poll_interval=args.tencent_poll_interval,
                max_polls=args.tencent_max_polls,
            ),
            provider,
            {"secret_id": secret_id, "secret_key": secret_key},
            used_cache,
        )

    raise ValueError(f"暂不支持 ASR provider: {provider}")


def create_llm_provider(args):
    provider = args.llm_provider
    if provider == "mimo":
        api_key = require_value(
            args.llm_api_key or args.api_key or provider_env(LLM_PROVIDER_DEFAULTS, provider),
            "MiMo LLM 需要 --api-key、--llm-api-key 或 MIMO_API_KEY。",
        )
        base_url = args.llm_base_url or args.base_url or provider_default(LLM_PROVIDER_DEFAULTS, provider, "base_url")
        model = args.llm_model or provider_default(LLM_PROVIDER_DEFAULTS, provider, "model")
        if not api_key.startswith("tp-"):
            print("警告: MiMo Token Plan API Key 通常以 'tp-' 开头。")
        return OpenAICompatibleLLMProvider(api_key, base_url, model, provider_name="mimo")

    api_key = require_value(
        args.llm_api_key or provider_env(LLM_PROVIDER_DEFAULTS, provider),
        f"{provider} LLM 需要 --llm-api-key 或对应环境变量。",
    )
    base_url = require_value(
        args.llm_base_url or provider_default(LLM_PROVIDER_DEFAULTS, provider, "base_url"),
        f"{provider} LLM 需要 --llm-base-url。",
    )
    model = require_value(
        args.llm_model or provider_default(LLM_PROVIDER_DEFAULTS, provider, "model"),
        f"{provider} LLM 需要 --llm-model。",
    )
    return OpenAICompatibleLLMProvider(api_key, base_url, model, provider_name=provider)


def validate_provider_defaults():
    required_llm = ("base_url", "model", "api_envs")
    for provider, values in LLM_PROVIDER_DEFAULTS.items():
        if provider == "openai-compatible":
            continue
        for key in required_llm:
            if not values.get(key):
                raise AssertionError(f"LLM provider {provider} missing {key}")

    for provider in ("mimo", "aliyun-qwen", "aliyun-funasr-flash"):
        values = ASR_PROVIDER_DEFAULTS[provider]
        for key in ("base_url", "model", "api_envs"):
            if not values.get(key):
                raise AssertionError(f"ASR provider {provider} missing {key}")

    stepfun = ASR_PROVIDER_DEFAULTS["stepfun"]
    for key in ("base_url", "plan_base_url", "model", "api_envs"):
        if not stepfun.get(key):
            raise AssertionError(f"ASR provider stepfun missing {key}")

    tencent = ASR_PROVIDER_DEFAULTS["tencent"]
    for key in ("engine_model_type", "region", "secret_id_envs", "secret_key_envs"):
        if not tencent.get(key):
            raise AssertionError(f"ASR provider tencent missing {key}")


def run_self_test():
    validate_provider_defaults()
    assert format_timecode(0) == "00:00"
    assert format_timecode(61) == "00:01"
    assert time_window_for_chunk(0, 3, 420) == ("00:00", "00:03")
    assert time_window_for_chunk(2, 3, 420) == ("00:06", "00:07")
    assert is_url("https://example.com/audio.mp3")
    assert is_bilibili_url("https://www.bilibili.com/video/BV1xx411c7mD")
    assert is_bilibili_url("https://b23.tv/abc123")
    assert not is_bilibili_url("https://example.com/watch?v=1")
    assert extract_bilibili_bvid("https://www.bilibili.com/video/BV1xx411c7mD?p=2") == "BV1xx411c7mD"

    transcript = (
        "[00:00-00:03]\n开场介绍。\n\n"
        "[00:03-00:06]\n讨论核心问题。\n\n"
        "[00:06-00:07]\n收尾总结。"
    )
    blocks = parse_transcript_blocks(transcript)
    assert [block["window"] for block in blocks] == [
        "00:00-00:03",
        "00:03-00:06",
        "00:06-00:07",
    ]

    class FakeLLM:
        def __init__(self):
            self.omitted_once = False

        def complete(self, messages, max_tokens):
            prompt = messages[-1]["content"]
            if "原始 ASR 转写文本：" in prompt:
                windows = re.findall(r"^- (\d{2}:\d{2}-\d{2}:\d{2})$", prompt, flags=re.MULTILINE)
                return "\n\n".join(
                    f"[{window}]\n校对后文本：{window} 内容已经补充标点、修正术语，并保持原意。"
                    for window in windows
                )


            windows = re.findall(r"^- (\d{2}:\d{2}-\d{2}:\d{2})$", prompt, flags=re.MULTILINE)
            repair = "缺失窗口修复任务" in prompt
            if (not repair) and (not self.omitted_once) and "00:03-00:06" in windows:
                windows = [window for window in windows if window != "00:03-00:06"]
                windows.append("09:99-10:00")
                self.omitted_once = True
            return "\n\n".join(
                f"## {window} 测试主题\n\n"
                f"这里概括 {window} 窗口的内容、重要性和论据。\n\n"
                f"> **核心观点**：{window} 的核心结论具有明确依据。\n"
                f"> **关键论据 / 金句**：论据：校对后文本说明该窗口内容保持原意。 "
                f"<!--依据：“校对后文本：{window} 内容已经补充标点、修正术语，并保持原意。”-->"
                for window in windows
            )

    metadata = {
        "title": "测试节目",
        "guest": "",
        "host": "",
        "series": "",
        "duration": "",
        "context_note": "",
        "terminology": "OpenAI, GitHub, Bilibili",
        "transcript_stage": "raw_asr",
    }
    calibrated = proofread_transcript(FakeLLM(), transcript, metadata, batch_size=2, min_ratio=0.1)
    assert "[00:00-00:03]" in calibrated
    assert "校对后文本" in calibrated
    assert [block["window"] for block in parse_transcript_blocks(calibrated)] == [
        "00:00-00:03",
        "00:03-00:06",
        "00:06-00:07",
    ]

    metadata["transcript_stage"] = "calibrated"
    report = generate_timeline_report(FakeLLM(), calibrated, metadata, batch_size=2, detailed=False)
    calibrated_blocks = parse_transcript_blocks(calibrated)
    validation = validate_timeline_report(calibrated_blocks, report)
    assert validation["expected_count"] == 3, validation
    assert validation["found_count"] == 3, validation
    assert not validation["missing"], validation
    assert not validation["extra"], validation
    assert not validation["duplicates"], validation
    assert validation["has_core_table"], validation
    assert validation["core_table_valid"], validation
    assert "09:99-10:00" not in report
    assert "00:03-00:06 测试主题" in report
    assert "> **核心观点**" not in report

    fallback = fallback_core_table(calibrated_blocks, split_report_sections(report)[0])
    assert "| 时间 | 章节 | 核心观点 | 关键论据 / 金句 |" in fallback
    assert "00:06-00:07" in fallback

    with tempfile.TemporaryDirectory(prefix="mimo_selftest_") as tmp:
        tmp_path = Path(tmp)
        prompt_root = export_ide_prompts(
            transcript,
            metadata,
            tmp_path,
            "selftest",
            batch_size=2,
            detailed=False,
            prompt_dir=tmp_path / "ide_prompts",
            transcript_path=tmp_path / "selftest_转写.txt",
        )
        assert (prompt_root / "README.md").exists()
        assert (prompt_root / "manifest.json").exists()
        assert len(list((prompt_root / "prompts").glob("*.prompt.md"))) == 2

        manual_sections = prompt_root / "sections"
        sections_by_window, _duplicates = split_report_sections(report)

        def with_selftest_row_metadata(window):
            source_by_window = {
                "00:00-00:03": "开场介绍。",
                "00:03-00:06": "讨论核心问题。",
                "00:06-00:07": "收尾总结。",
            }
            detail_by_window = {
                "00:00-00:03": "本窗口完成节目的开场介绍。",
                "00:03-00:06": "本窗口进入核心问题的讨论。",
                "00:06-00:07": "本窗口完成节目的收尾总结。",
            }
            return (
                sections_by_window[window]
                + f"\n\n> **核心观点**：{window} 的手动合并结论有明确依据。"
                + f"\n> **关键论据 / 金句**：背景：{detail_by_window[window]} "
                + f"<!--依据：“{source_by_window[window]}”-->"
            )

        (manual_sections / "batch_001.md").write_text(
            "\n\n".join(
                with_selftest_row_metadata(window)
                for window in ("00:00-00:03", "00:03-00:06")
            ),
            encoding="utf-8",
        )
        (manual_sections / "batch_002.md").write_text(
            with_selftest_row_metadata("00:06-00:07"),
            encoding="utf-8",
        )
        manual_report = generate_manual_report(transcript, metadata, manual_sections)
        manual_validation = validate_timeline_report(blocks, manual_report)
        assert manual_validation["expected_count"] == 3, manual_validation
        assert manual_validation["found_count"] == 3, manual_validation
        assert manual_validation["has_core_table"], manual_validation

        calibrated_blocks = parse_transcript_blocks(calibrated)
        visual_windows = [block["window"] for block in calibrated_blocks]
        visual_manifest = {
            "version": 1,
            "overview": {
                "text": "<unsafe> self-test overview",
                "source_windows": visual_windows,
            },
            "core_insights": [{
                "text": "Every visual claim remains evidence-linked.",
                "source_windows": visual_windows,
            }],
            "chapters": [
                {
                    "id": "selftest",
                    "title": {"text": "Self-test chapter", "source_windows": visual_windows},
                    "summary": {
                        "text": "All calibrated windows remain available.",
                        "source_windows": visual_windows,
                    },
                    "source_windows": visual_windows,
                    "evidence": [
                        {"window": block["window"], "label": "Calibrated evidence"}
                        for block in calibrated_blocks
                    ],
                    "visuals": [],
                    "frame_priority": 100,
                }
            ],
        }
        audio_result = render_visual_brief(
            calibrated_transcript_blocks=calibrated_blocks,
            validated_timeline_report=report,
            trusted_metadata={"title": "Self-test audio", "duration_seconds": 420},
            media_source={"kind": "audio", "url": None},
            manifest=visual_manifest,
            output_destination=tmp_path / "selftest_audio.html",
        )
        audio_html = audio_result.html_path.read_text(encoding="utf-8")
        assert "&lt;unsafe&gt;" in audio_html
        assert "editorial-insight" in audio_html
        assert (audio_result.assets_dir / "frames").is_dir()

        source_frame = tmp_path / "selftest.webp"
        source_frame.write_bytes(b"deterministic-frame-metadata-fixture")
        video_result = render_visual_brief(
            calibrated_transcript_blocks=calibrated_blocks,
            validated_timeline_report=report,
            trusted_metadata={"title": "Self-test video", "duration_seconds": 420},
            media_source={"kind": "local-video", "url": None},
            manifest=visual_manifest,
            output_destination=tmp_path / "selftest_video.html",
            frame_assets=[
                {
                    "chapter_id": "selftest",
                    "source_window": calibrated_blocks[0]["window"],
                    "timestamp_seconds": 1,
                    "path": source_frame,
                    "width": 640,
                    "height": 360,
                    "alt": "Self-test source frame",
                    "caption": "Deterministic frame metadata",
                }
            ],
        )
        video_html = video_result.html_path.read_text(encoding="utf-8")
        assert 'loading="lazy" decoding="async"' in video_html
        assert (video_result.assets_dir / "frames" / "001_00-00_00-03.webp").is_file()

    print("self-test OK")

# ============================================================
# ASR transcription
# ============================================================

def _retry_after_seconds(error):
    if _http_status(error) != 429:
        return None
    headers = getattr(error, "headers", None) or getattr(getattr(error, "response", None), "headers", {})
    value = next((str(v).strip() for k, v in (headers or {}).items() if k.lower() == "retry-after"), "")
    if re.fullmatch(r"[0-9]{1,9}", value):
        return int(value)
    try:
        when = parsedate_to_datetime(value)
        if when.tzinfo is not None:
            return max(0, math.ceil(when.timestamp() - time.time()))
    except (ValueError, TypeError, OSError, OverflowError):
        return None
    return None


def is_transport_error(exc):
    status = _http_status(exc)
    if status is not None:
        return status == 408
    if isinstance(exc, (URLError, TimeoutError, ConnectionError)):
        return True
    message = str(exc).lower()
    markers = (
        "timed out",
        "timeout",
        "unexpected_eof",
        "unexpected eof",
        "connection reset",
        "remote end closed",
        "ssl:",
    )
    return any(marker in message for marker in markers)


def transcribe_chunk_with_retry(
    asr_provider,
    chunk_path,
    chunk_index,
    total_chunks,
    window_label,
    sleep_fn=time.sleep,
):
    rate_limit_failures = 0
    risk_block_failures = 0
    generic_failures = 0
    attempts = 0
    while True:
        attempts += 1
        try:
            print(
                f"  转写片段 {chunk_index + 1}/{total_chunks} ({window_label})...",
                end="",
                flush=True,
            )
            result = asr_provider.transcribe_chunk(chunk_path)
            print(f" 完成 ({len(result or '')} 字符)")
            return result or ""
        except Exception as e:
            status = _http_status(e)
            is_risk_block = status in (None, 400) and "risk blocked" in str(e).lower()
            permanent = status is not None and 400 <= status < 500 and status not in (408, 429)
            if (is_authentication_error(e) or (permanent and not is_risk_block)
                    or attempts >= ASR_RATE_LIMIT_RETRIES):
                print(f" 失败: {e}")
                raise
            if is_risk_block:
                if risk_block_failures >= MAX_RETRIES - 1:
                    print(f" 失败: {e}")
                    raise ASRContentBlockedError(str(e)) from e
                delay = RETRY_BASE_DELAY * (2 ** risk_block_failures)
                risk_block_failures += 1
            elif status == 429:
                delay = _retry_after_seconds(e)
                if delay is None:
                    delay = min(ASR_RATE_LIMIT_BASE_DELAY * (2 ** rate_limit_failures),
                                ASR_RATE_LIMIT_MAX_DELAY)
                rate_limit_failures += 1
            else:
                if generic_failures >= MAX_RETRIES - 1:
                    print(f" 失败: {e}")
                    if is_transport_error(e):
                        raise ASRTransportError(str(e)) from e
                    raise
                delay = RETRY_BASE_DELAY * (2 ** generic_failures)
                generic_failures += 1
            print(f" 失败，{delay}s 后重试... ({e})")
            sleep_fn(delay)


def _json_digest(value):
    data = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _checkpoint_identity(audio_path, checkpoint_id, provider, segment_minutes, duration_seconds):
    # Hash the actual audio, including when a URL or video is resolved to a new temp path.
    digest = hashlib.sha256()
    with Path(audio_path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    # Allowlist recognition settings. Never serialize client objects, URLs or keys.
    fields = ("name", "model", "language", "base_url", "endpoint", "region",
              "engine_model_type", "res_text_format")
    settings = {key: getattr(provider, key, None) for key in fields}
    return {
        "version": ASR_CHECKPOINT_VERSION,
        "input_sha256": _json_digest(str(checkpoint_id)),
        "audio_sha256": digest.hexdigest(),
        "settings_sha256": _json_digest(settings),
        "segment_minutes": segment_minutes,
        "duration_seconds": None if duration_seconds is None else round(float(duration_seconds), 3),
    }


def _checkpoint_issue(data, identity, expected_windows):
    if not isinstance(data, dict) or data.get("version") != ASR_CHECKPOINT_VERSION:
        return "版本不兼容"
    if any(data.get(key) != value or key not in data for key, value in identity.items()):
        return "输入、音频或识别参数不匹配"
    blocks = data.get("blocks")
    if not isinstance(blocks, list) or len(blocks) > len(expected_windows):
        return "窗口数量异常"
    for index, block in enumerate(blocks):
        if (not isinstance(block, dict) or set(block) != {"window", "text"}
                or block["window"] != expected_windows[index]
                or not isinstance(block["text"], str) or not block["text"].strip()):
            return "窗口不是有效的连续前缀"
    if data.get("checksum") != _json_digest([identity, blocks]):
        return "断点内容校验失败"
    return None


def _load_asr_checkpoint(path, identity, expected_windows):
    path = Path(path)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        issue = _checkpoint_issue(data, identity, expected_windows)
    except (UnicodeError, json.JSONDecodeError):
        issue = "断点文件损坏"
    if issue is None:
        return data["blocks"]
    # Preserve old progress for inspection. A filesystem error must stop the run.
    backup = path.with_name(f"{path.name}.{time.time_ns()}.bak")
    path.rename(backup)
    print(f"ASR checkpoint {issue}，已保留为 {backup.name}，将从首窗重新转写。")
    return []


def _write_asr_checkpoint(path, identity, blocks):
    payload = dict(identity, blocks=blocks, checksum=_json_digest([identity, blocks]))
    _atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2))


def _atomic_write_text(path, text):
    atomic_text(path, text)


def _transcribe_asr_part(provider, chunk, index, count, label, sleep_fn, *, split_depth=0):
    if isinstance(provider, AliyunFunASRFlashProvider) and is_effectively_silent(chunk):
        print(f"  跳过静音片段 {index + 1}/{count} ({label})：音轨低于可用响度阈值")
        return None
    try:
        text = transcribe_chunk_with_retry(provider, chunk, index, count, label, sleep_fn=sleep_fn)
    except Exception as exc:
        if _http_status(exc) != 413:
            raise
        # Work only inside this window. Never submit the same oversized payload again.
        if split_depth >= 4:
            raise RuntimeError(f"ASR 413: {label} 已达拆分上限，请降低音频码率。") from exc
        duration = get_audio_duration(chunk)
        seconds = min(60, (duration or 60) / 2)
        with tempfile.TemporaryDirectory(prefix="asr_413_") as tmp:
            parts = chunk_audio(chunk, Path(tmp), segment_minutes=seconds / 60)
            original_size = Path(chunk).stat().st_size
            if len(parts) < 2 or any(part.stat().st_size >= original_size for part in parts):
                raise RuntimeError(f"ASR 413: {label} 无法继续缩短，请降低音频码率。") from exc
            print(f"  HTTP 413，窗口 {label} 缩短为 {len(parts)} 个子片段")
            texts = [
                _transcribe_asr_part(provider, part, i, len(parts), f"{label} part {i+1}",
                                     sleep_fn, split_depth=split_depth + 1)
                for i, part in enumerate(parts)
            ]
            return None if all(t is None for t in texts) else "\n".join(t.strip() for t in texts if t)
    persist_successful_asr_credentials(provider)
    return text


def transcribe_audio(
    asr_provider,
    audio_path,
    temp_dir,
    segment_minutes,
    duration_seconds=None,
    checkpoint_path=None,
    checkpoint_id=None,
    retry_sleep=time.sleep,
    cache=DISABLED,
):
    if duration_seconds is None:
        duration_seconds = get_audio_duration(audio_path)
    if duration_seconds:
        print(f"音频时长: {format_duration(duration_seconds)}")

    print(f"按 {segment_minutes} 分钟/段分片...")
    chunks = chunk_audio(audio_path, temp_dir, segment_minutes)
    print(f"共 {len(chunks)} 个片段")

    expected_windows = []
    for index in range(len(chunks)):
        start_label, end_label = time_window_for_chunk(index, segment_minutes, duration_seconds)
        expected_windows.append(f"{start_label}-{end_label}")
    checkpoint_id = checkpoint_id or str(Path(audio_path).resolve())
    transcript_blocks = []
    if checkpoint_path or cache.root:
        identity = _checkpoint_identity(
            audio_path, checkpoint_id, asr_provider, segment_minutes, duration_seconds
        )
        if checkpoint_path:
            transcript_blocks = _load_asr_checkpoint(checkpoint_path, identity, expected_windows)
        completed = cache.slot("asr", [identity, expected_windows])
        saved = completed.load(lambda data: _checkpoint_issue(data, identity, expected_windows) is None
                               and len(data["blocks"]) == len(expected_windows))
        if saved:
            print(f"恢复已完成的 ASR 转写，跳过 {len(chunks)} 个片段的上传。")
            return blocks_to_transcript(saved["blocks"])
    if transcript_blocks:
        print(f"恢复 ASR checkpoint: {len(transcript_blocks)}/{len(chunks)} 个窗口")
    for i, chunk in enumerate(chunks):
        window_label = expected_windows[i]
        if i < len(transcript_blocks):
            print(f"  跳过已完成片段 {i + 1}/{len(chunks)} ({window_label})")
            continue
        try:
            transcript = _transcribe_asr_part(
                asr_provider, chunk, i, len(chunks), window_label, retry_sleep,
            )
        except (ASRContentBlockedError, ASRTransportError) as fallback_error:
            fallback_dir = Path(temp_dir) / f"asr_fallback_{i:03d}"
            fallback_dir.mkdir(parents=True, exist_ok=True)
            subchunks = chunk_audio(chunk, fallback_dir, segment_minutes=1)
            fallback_reason = (
                "risk blocked"
                if isinstance(fallback_error, ASRContentBlockedError)
                else "网络传输持续失败"
            )
            print(
                f"  窗口 {window_label} {fallback_reason}，"
                f"改用 {len(subchunks)} 个同窗内子片段"
            )
            subtexts = []
            for subindex, subchunk in enumerate(subchunks, start=1):
                subtext = _transcribe_asr_part(
                    asr_provider,
                    subchunk,
                    subindex - 1,
                    len(subchunks),
                    f"{window_label} part {subindex}/{len(subchunks)}",
                    sleep_fn=retry_sleep,
                )
                if subtext is not None:
                    subtexts.append(subtext.strip())
            transcript = "\n".join(filter(None, subtexts)) if subtexts else None
        if transcript is None:
            transcript = f"（{SILENT_WINDOW_TEXT}。）"
        transcript = transcript.strip() or "（此窗口未返回可用转写文本。）"
        transcript_blocks.append({"window": window_label, "text": transcript})
        if checkpoint_path:
            _write_asr_checkpoint(checkpoint_path, identity, transcript_blocks)

    if cache.root and transcript_blocks:
        completed.save(dict(identity, blocks=transcript_blocks, checksum=_json_digest([identity, transcript_blocks])))
    full_transcript = blocks_to_transcript(transcript_blocks)
    print(f"\n转写完成，总字数: {len(full_transcript)} 字符")
    return full_transcript


# ============================================================
# Transcript and report validation
# ============================================================

def parse_transcript_blocks(transcript):
    matches = list(WINDOW_RE.finditer(transcript or ""))
    blocks = []
    for i, match in enumerate(matches):
        start = match.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(transcript)
        text = transcript[start:end].strip()
        blocks.append({"window": match.group(1), "text": text})
    return blocks


def blocks_to_transcript(blocks):
    return "\n\n".join(f"[{block['window']}]\n{block['text'].strip()}" for block in blocks)


def count_transcript_windows(transcript):
    return len(parse_transcript_blocks(transcript))


def extract_time_sections(markdown):
    return SECTION_HEADING_RE.findall(markdown or "")


def validate_timeline_report(transcript_or_blocks, report):
    blocks = (
        parse_transcript_blocks(transcript_or_blocks)
        if isinstance(transcript_or_blocks, str)
        else transcript_or_blocks
    )
    expected = [block["window"] for block in blocks]
    found = extract_time_sections(report)
    found_set = set(found)
    expected_set = set(expected)
    duplicates = sorted({window for window in found if found.count(window) > 1})
    has_core_table = (
        re.search(r"^##\s+核心观点速览\b", report or "", flags=re.MULTILINE) is not None
        and "| 时间 | 章节 | 核心观点 | 关键论据 / 金句 |" in (report or "")
    )
    core_table = validate_core_table(blocks, report) if has_core_table else {
        "valid": False,
        "errors": ["missing core table"],
        "rows": [],
    }
    if core_table["valid"]:
        try:
            global_summary.check_links(report, core_table["rows"], blocks)
        except ValueError as exc:
            core_table["valid"] = False
            core_table["errors"].append(str(exc))
    return {
        "expected_count": len(expected),
        "found_count": len(found),
        "missing": [window for window in expected if window not in found_set],
        "extra": [window for window in found if window not in expected_set],
        "duplicates": duplicates,
        "has_core_table": has_core_table,
        "core_table_valid": core_table["valid"],
        "core_table": core_table,
    }


def validate_section_map(blocks, sections_by_window):
    expected = [block["window"] for block in blocks]
    found = set(sections_by_window)
    invalid_row_metadata = {}
    for block in blocks:
        window = block["window"]
        if window not in sections_by_window:
            continue
        issues = validate_section_row_metadata(block, sections_by_window[window])
        if issues:
            invalid_row_metadata[window] = issues
    return {
        "expected_count": len(expected),
        "found_count": len(found),
        "missing": [window for window in expected if window not in found],
        "extra": [window for window in found if window not in set(expected)],
        "invalid_row_metadata": invalid_row_metadata,
    }


def section_title(section):
    first_line = (section or "").splitlines()[0] if section else ""
    match = re.match(r"^##\s+\d{2}:\d{2}-\d{2}:\d{2}\s+(.+)$", first_line)
    return (match.group(1).strip() if match else "窗口摘要").replace("|", " ")


TIMELINE_CORE_LINE_RE = re.compile(
    r"^>\s*\*\*核心观点\*\*[：:]\s*(.+?)\s*$",
    flags=re.MULTILINE,
)
TIMELINE_SUPPORT_LINE_RE = re.compile(
    r"^>\s*\*\*关键论据\s*/\s*金句\*\*[：:]\s*(.+?)\s*$",
    flags=re.MULTILINE,
)


def timeline_row_metadata(section):
    core_match = TIMELINE_CORE_LINE_RE.search(section or "")
    support_match = TIMELINE_SUPPORT_LINE_RE.search(section or "")
    return {
        "core_claim": core_match.group(1).strip() if core_match else "",
        "support": support_match.group(1).strip() if support_match else "",
    }


def strip_timeline_row_metadata(section):
    lines = []
    for line in (section or "").splitlines():
        if TIMELINE_CORE_LINE_RE.fullmatch(line) or TIMELINE_SUPPORT_LINE_RE.fullmatch(line):
            continue
        lines.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def section_body_sentences(section):
    body_lines = []
    for line in strip_timeline_row_metadata(section).splitlines()[1:]:
        line = line.strip()
        if not line or line.startswith((">", "#")):
            continue
        body_lines.append(line)
    return source_sentences("\n".join(body_lines))


def section_first_claim(section):
    metadata_claim = timeline_row_metadata(section)["core_claim"]
    if metadata_claim:
        return metadata_claim.replace("|", "｜")
    for sentence in section_body_sentences(section):
        claim = sentence.strip().replace("|", "｜")
        if claim:
            return claim
    return "该窗口内容较少或转写质量有限。"


CORE_QUOTE_CUES = (
    "最重要",
    "关键",
    "真正",
    "本质",
    "原因",
    "不是",
    "而是",
    "意味着",
    "如果",
    "只有",
    "应该",
    "不能",
    "必须",
    "因为",
    "所以",
)
TRANSCRIPT_PLACEHOLDER_RE = re.compile(
    r"^(?:此|本)?窗口?(?:未返回|没有|无)(?:可用|有效)?"
    r"(?:语音|转写(?:文本)?|文本)$|^(?:ASR)?转写失败$",
    flags=re.IGNORECASE,
)
CORE_QUOTE_MIN_LENGTH = 15
CORE_QUOTE_MAX_LENGTH = 140
INCOMPLETE_QUOTE_ENDINGS = ("，", ",", "：", ":", "、", "—", "-", "…")
DISCOURSE_PREFIX_RE = re.compile(
    r"^(?:(?:嗯+|呃+|啊+|对+)(?:[，,、：:\s]+|$)|"
    r"(?:我觉得|我感觉|就是说|就是|换句话说|然后|所以说|比如说|你看|"
    r"一个阶段就是)[，,、：:\s]*)+",
    flags=re.IGNORECASE,
)
AMBIGUOUS_QUOTE_PREFIX_RE = re.compile(
    r"^(?:而是|但是|所以|因为|然后|甚至|同时|还有|"
    r"这(?:件事|个事|个事情|种可能性)|"
    r"它(?:是|也|就|并|可能|虽然)|这个(?:就是|其实|事情))"
)
LOW_VALUE_QUOTE_PREFIX_RE = re.compile(
    r"^(?:大家好|今天我们的嘉宾|今天我邀请|那今天我邀请|嘉宾是|接下来|"
    r"我叫|你是不是|你觉得|我想先|那我问|能不能|为什么|请你|介绍一下)"
)
GENERIC_EVIDENCE_MARKERS = (
    "依据正文",
    "依据转写",
    "支撑细节",
    "该窗口内容较少",
    "该窗口内容有限",
)
NO_EVIDENCE_TEXT = "无可用证据（该窗口无有效转写）"
GROUNDED_SUPPORT_RE = re.compile(
    r"^(论据|背景)[：:]\s*(.+?)\s*"
    r"<!--\s*依据[：:]\s*[“\"](.+?)[”\"]\s*-->$"
)


def source_sentences(text):
    return [
        match.group(0).strip()
        for match in re.finditer(
            r".+?(?:[。！？!?]+|\.(?!\d)|\n+|$)",
            text or "",
            flags=re.DOTALL,
        )
        if match.group(0).strip()
    ]


def relevance_terms(text):
    chinese = "".join(re.findall(r"[\u4e00-\u9fff]", text or ""))
    terms = {chinese[index:index + 2] for index in range(max(0, len(chinese) - 1))}
    terms.update(
        token.lower()
        for token in re.findall(r"[A-Za-z][A-Za-z0-9._+-]{2,}", text or "")
    )
    return terms


def bounded_source_passages(text, max_length=CORE_QUOTE_MAX_LENGTH):
    passages = []
    for sentence in source_sentences(text):
        clauses = re.split(r"(?<=[，,：:])", sentence)
        suffixes = [sentence]
        suffixes.extend("".join(clauses[index:]) for index in range(1, len(clauses)))
        for passage in suffixes:
            trimmed = DISCOURSE_PREFIX_RE.sub("", passage).strip()
            if CORE_QUOTE_MIN_LENGTH <= len(trimmed) <= max_length:
                passages.append(trimmed)
    return list(dict.fromkeys(passages))


def window_has_usable_speech(block_text):
    text = (block_text or "").strip()
    if not text:
        return False
    normalized = re.sub(r"^[（(\[【\s]+|[。.!！）)\]】\s]+$", "", text).strip()
    if normalized == SILENT_WINDOW_TEXT or TRANSCRIPT_PLACEHOLDER_RE.fullmatch(normalized):
        return False
    return len(re.findall(r"[\u4e00-\u9fffA-Za-z0-9]", text)) >= 2


def _drops_qualifier(span, block_text):
    """An exact substring may exclude the negation or leading digits of a fact."""
    if not span:
        return False
    for match in re.finditer(re.escape(span), block_text):
        before = block_text[max(0, match.start() - 12):match.start()].rstrip()
        if re.search(r"(?:不|未|没|无|没有|并非|不能|不会|未能|无法|不再|\bnot|\bnever)$", before, re.I):
            continue
        if span[0].isdigit() and re.search(r"[\d.+\-]$", before):
            continue
        return False
    return True


def quote_quality_issues(quote, block_text):
    quote = (quote or "").strip()
    issues = []
    if quote not in (block_text or ""):
        issues.append("quote is not an exact span from its transcript window")
    elif _drops_qualifier(quote, block_text):
        issues.append("quote omits a negation or part of a number")
    if not (CORE_QUOTE_MIN_LENGTH <= len(quote) <= CORE_QUOTE_MAX_LENGTH):
        issues.append("quote length is outside the supported range")
    if quote.endswith(INCOMPLETE_QUOTE_ENDINGS):
        issues.append("quote ends as an incomplete fragment")
    if not quote.endswith(("。", "！", "!", ".")):
        issues.append("quote is not a complete declarative sentence")
    if re.search(r"(?:因为|所以|但是|然后|而且|如果|包括|比如)[。！!]$", quote):
        issues.append("quote ends with a dangling connective")
    if "？" in quote or "?" in quote:
        issues.append("quote is a question rather than supporting evidence")
    filler_count = len(re.findall(r"(?:呃|嗯|啊|这个|那个|就是说|我觉得)", quote))
    if filler_count >= 2:
        issues.append("quote contains too much conversational filler")
    if re.search(
        r"(?:不如果如果|如果如果|我我|你你|他他|的的|是是|有有|在在|"
        r"很很|比较比较|这个这个|那个那个|一个一个|新新|产品产品|然后然后|对对|呃呃)",
        quote,
    ):
        issues.append("quote contains obvious ASR repetition or stuttering")
    if "|" in quote:
        issues.append("quote contains an unsafe table delimiter")
    if DISCOURSE_PREFIX_RE.match(quote):
        issues.append("quote starts with conversational scaffolding")
    if AMBIGUOUS_QUOTE_PREFIX_RE.match(quote):
        issues.append("quote depends on missing prior context")
    if LOW_VALUE_QUOTE_PREFIX_RE.match(quote):
        issues.append("quote is an introduction or host prompt")
    return issues


def select_core_quote(block_text, section):
    block_text = (block_text or "").strip()
    if not window_has_usable_speech(block_text):
        return ""

    candidates = [
        passage
        for passage in bounded_source_passages(block_text)
        if not quote_quality_issues(passage, block_text)
    ]
    if not candidates:
        return ""

    context_terms = relevance_terms(
        f"{section_title(section)} {section_first_claim(section)}"
    )

    def score(sentence):
        sentence_terms = relevance_terms(sentence)
        overlap = len(context_terms.intersection(sentence_terms))
        cue_score = sum(1 for cue in CORE_QUOTE_CUES if cue in sentence)
        paired_claim_bonus = 12 if (
            ("不是" in sentence and "而是" in sentence)
            or ("因为" in sentence and "所以" in sentence)
            or ("虽然" in sentence and "但是" in sentence)
        ) else 0
        specificity = min(
            6,
            len(re.findall(r"[A-Za-z][A-Za-z0-9._+-]*|\d+(?:\.\d+)?%?", sentence)),
        )
        target_length_bonus = (
            10 if 24 <= len(sentence) <= 110 else -abs(len(sentence) - 67) * 0.12
        )
        return (
            overlap * 8
            + cue_score * 6
            + paired_claim_bonus
            + specificity * 2
            + target_length_bonus
        )

    relevant_candidates = [
        candidate
        for candidate in candidates
        if context_terms.intersection(relevance_terms(candidate))
    ]
    if not relevant_candidates:
        return ""
    best = max(relevant_candidates, key=score)
    return best if score(best) >= 8 else ""


def quote_is_exceptional(quote, section):
    if not quote:
        return False
    context_terms = relevance_terms(f"{section_title(section)} {section_first_claim(section)}")
    overlap = len(context_terms.intersection(relevance_terms(quote)))
    paired_claim = (
        ("不是" in quote and "而是" in quote)
        or ("虽然" in quote and "但是" in quote)
        or ("有限" in quote and "无限" in quote)
        or bool(re.search(r"finite.+infinite", quote, flags=re.IGNORECASE))
    )
    distinctive_cue = any(
        cue in quote
        for cue in ("最重要", "关键", "本质", "意味着", "赢家通吃", "必须", "只有")
    )
    if any(marker in section_title(section) for marker in ("开场", "介绍", "履历")):
        return False
    return len(quote) <= 100 and (
        paired_claim
        or (overlap >= 4 and distinctive_cue)
    )


def grounding_anchor_issues(anchor, block_text):
    anchor = (anchor or "").strip()
    issues = []
    if anchor not in (block_text or ""):
        issues.append("grounding anchor is not an exact span from its transcript window")
    elif _drops_qualifier(anchor, block_text):
        issues.append("grounding anchor omits a negation or part of a number")
    if len(re.findall(r"[\u4e00-\u9fffA-Za-z0-9]", anchor)) < 2:
        issues.append("grounding anchor is too short")
    if len(anchor) > 220:
        issues.append("grounding anchor is too long")
    if "|" in anchor or "-->" in anchor:
        issues.append("grounding anchor contains unsafe Markdown")
    return issues


def support_grounding_issues(detail, anchor):
    detail_terms = relevance_terms(detail)
    anchor_terms = relevance_terms(anchor)
    overlap = detail_terms.intersection(anchor_terms)
    if len(overlap) < 2:
        return ["support does not share enough concrete content with its source anchor"]
    return contradiction_issues(detail, anchor)


def select_grounding_anchor(block_text, context):
    candidates = []
    for sentence in source_sentences(block_text):
        sentence = sentence.strip()
        if 2 <= len(re.findall(r"[\u4e00-\u9fffA-Za-z0-9]", sentence)) and len(sentence) <= 220:
            candidates.append(sentence)
    if not candidates:
        return ""
    context_terms = relevance_terms(context)

    def score(candidate):
        overlap = len(context_terms.intersection(relevance_terms(candidate)))
        specificity = min(
            8,
            len(re.findall(r"[A-Za-z][A-Za-z0-9._+-]*|\d+(?:\.\d+)?%?", candidate)),
        )
        return overlap * 6 + specificity * 2 - abs(len(candidate) - 80) * 0.03

    best = max(candidates, key=score)
    return best if len(context_terms.intersection(relevance_terms(best))) >= 2 else ""


def select_key_evidence(section, core_claim):
    candidates = []
    for index, sentence in enumerate(section_body_sentences(section)):
        sentence = sentence.strip()
        if not sentence or sentence == core_claim or len(sentence) < 12:
            continue
        if sentence.endswith(("…", "...")) or any(
            marker in sentence for marker in GENERIC_EVIDENCE_MARKERS
        ):
            continue
        candidates.append((index, sentence))
    if not candidates:
        return ""

    title_terms = relevance_terms(f"{section_title(section)} {core_claim}")

    def score(item):
        index, sentence = item
        overlap = len(title_terms.intersection(relevance_terms(sentence)))
        evidence_cues = sum(
            marker in sentence
            for marker in (
                "因为", "因此", "所以", "意味着", "例如", "比如", "数据", "案例",
                "机制", "如果", "只有", "相比", "从而", "但", "却", "而", "仍",
            )
        )
        specificity = min(
            8,
            len(re.findall(r"[A-Za-z][A-Za-z0-9._+-]*|\d+(?:\.\d+)?%?", sentence)),
        )
        length_bonus = (
            8 if 24 <= len(sentence) <= 140 else -abs(len(sentence) - 82) * 0.08
        )
        return overlap * 4 + evidence_cues * 5 + specificity * 2 + length_bonus - index * 0.2

    return max(candidates, key=score)[1].replace("|", "｜")


def normalize_structured_support(support, block_text, section=""):
    value = (support or "").strip().replace("|", "｜")
    quote_match = re.fullmatch(r"原话[：:]\s*[“\"](.+?)[”\"]", value)
    if quote_match:
        quote = quote_match.group(1).strip()
        if not quote_quality_issues(quote, block_text) and quote_is_exceptional(quote, section):
            return f"原话：“{quote}”"
        return ""
    grounded_match = GROUNDED_SUPPORT_RE.fullmatch(value)
    if grounded_match:
        label, detail, anchor = (part.strip() for part in grounded_match.groups())
        minimum_detail_length = 10 if label == "论据" else 4
        if (
            len(detail) >= minimum_detail_length
            and not detail.endswith(("…", "..."))
            and not any(marker in detail for marker in GENERIC_EVIDENCE_MARKERS)
            and not grounding_anchor_issues(anchor, block_text)
            and not support_grounding_issues(detail, anchor)
        ):
            return f'{label}：{detail} <!--依据：“{anchor}”-->'
        return ""
    if value == NO_EVIDENCE_TEXT and not window_has_usable_speech(block_text):
        return value
    return ""


def validate_section_row_metadata(block, section):
    row = timeline_row_metadata(section)
    claim = row["core_claim"]
    support = row["support"]
    issues = []
    core_matches = TIMELINE_CORE_LINE_RE.findall(section or "")
    support_matches = TIMELINE_SUPPORT_LINE_RE.findall(section or "")
    if len(core_matches) != 1 or len(support_matches) != 1:
        issues.append("section must contain exactly one of each row-metadata line")
    nonempty_lines = [line for line in (section or "").splitlines() if line.strip()]
    if (
        len(nonempty_lines) < 2
        or not TIMELINE_CORE_LINE_RE.fullmatch(nonempty_lines[-2])
        or not TIMELINE_SUPPORT_LINE_RE.fullmatch(nonempty_lines[-1])
    ):
        issues.append("row metadata must be the final two lines in the required order")
    if not claim:
        issues.append("missing `核心观点` metadata")
    else:
        if len(claim) > 50:
            issues.append("core claim exceeds 50 characters")
        if window_has_usable_speech(block.get("text")):
            issues.extend(contradiction_issues(claim, block["text"], claim=True))
        if claim.endswith(("…", "...")):
            issues.append("core claim is mechanically truncated")
        if "|" in claim:
            issues.append("core claim contains a table delimiter")
        if claim.strip("。！？!? ") == section_title(section).strip("。！？!? "):
            issues.append("core claim merely repeats the section title")
        if any(marker in claim for marker in ("本节介绍", "本窗口介绍", "核心观点", "内容概括")):
            issues.append("core claim is generic rather than substantive")
    if not support:
        issues.append("missing `关键论据 / 金句` metadata")
    else:
        if "|" in support:
            issues.append("support metadata contains a table delimiter")
        if not normalize_structured_support(support, block.get("text", ""), section):
            issues.append("support metadata is weak, malformed, or ungrounded")
            grounded = GROUNDED_SUPPORT_RE.fullmatch(support)
            if grounded:
                issues.extend(support_grounding_issues(grounded[2], grounded[3]))
    return issues


def escape_table_cell(value):
    return re.sub(r"\s+", " ", value or "").strip().replace("|", "｜")


def fallback_core_table(blocks, sections_by_window):
    rows = [
        "## 核心观点速览",
        "",
        "| 时间 | 章节 | 核心观点 | 关键论据 / 金句 |",
        "|------|------|----------|------------------|",
    ]
    for block in blocks:
        window = block["window"]
        section = sections_by_window.get(window, "")
        block_text = block.get("text", "")
        row_metadata = timeline_row_metadata(section)
        core_claim = row_metadata["core_claim"] or section_first_claim(section)
        evidence = normalize_structured_support(row_metadata["support"], block_text, section)
        if not evidence and window_has_usable_speech(block_text):
            quote = select_core_quote(block_text, section)
            key_evidence = select_key_evidence(section, core_claim)
            anchor = select_grounding_anchor(
                block_text,
                f"{section_title(section)} {core_claim} {key_evidence}",
            )
            if quote and quote_is_exceptional(quote, section):
                evidence = f"原话：“{quote}”"
            elif quote:
                evidence = f'论据：{quote} <!--依据：“{quote}”-->'
            elif key_evidence and anchor and not support_grounding_issues(key_evidence, anchor):
                evidence = f'论据：{key_evidence} <!--依据：“{anchor}”-->'
            elif anchor:
                evidence = f'论据：{anchor} <!--依据：“{anchor}”-->'
            else:
                background_anchor = next(iter(source_sentences(block_text)), "").strip()
                if len(background_anchor) > 220:
                    background_anchor = block_text[:180].strip()
                if background_anchor:
                    evidence = (
                        f'背景：{background_anchor} '
                        f'<!--依据：“{background_anchor}”-->'
                    )
                else:
                    evidence = NO_EVIDENCE_TEXT
        elif not evidence:
            evidence = NO_EVIDENCE_TEXT
        rows.append(
            f"| {window} | {escape_table_cell(section_title(section))} | "
            f"{escape_table_cell(core_claim)} | {escape_table_cell(evidence)} |"
        )
    return "\n".join(rows)


def validate_core_table(blocks, markdown):
    rows, errors = core_table_rows(markdown)
    expected = [block["window"] for block in blocks]
    found = [row[0] for row in rows]
    if found != expected:
        errors.append(
            f"table windows must match transcript order: expected {expected}, found {found}"
        )

    block_by_window = {block["window"]: block for block in blocks}
    seen = set()
    for row in rows:
        window, chapter, claim, support = row
        if window in seen:
            errors.append(f"duplicate table window: {window}")
        seen.add(window)
        if window not in block_by_window:
            errors.append(f"unknown table window: {window}")
            continue
        if not chapter or not claim:
            errors.append(f"empty chapter or core claim: {window}")
        if claim.endswith(("…", "...")):
            errors.append(f"mechanically truncated core claim: {window}")

        block_text = block_by_window[window].get("text", "")
        if window_has_usable_speech(block_text):
            for issue in contradiction_issues(claim, block_text, claim=True):
                errors.append(f"{window}: core claim {issue}")
        quote_match = re.fullmatch(r"(?:原话[：:]\s*)?[“\"](.+?)[”\"]", support)
        if quote_match:
            quote = quote_match.group(1).strip()
            for issue in quote_quality_issues(quote, block_text):
                errors.append(f"{window}: {issue}")
            quote_section = f"## {window} {chapter}\n\n{claim}"
            if not quote_is_exceptional(quote, quote_section):
                errors.append(f"{window}: quote is complete but not distinctive enough for a gold quote")
            continue
        grounded_match = GROUNDED_SUPPORT_RE.fullmatch(support)
        if grounded_match:
            label, detail, anchor = (part.strip() for part in grounded_match.groups())
            minimum_detail_length = 10 if label == "论据" else 4
            if len(detail) < minimum_detail_length or any(
                marker in detail for marker in GENERIC_EVIDENCE_MARKERS
            ):
                errors.append(f"weak or placeholder {label}: {window}")
            for issue in grounding_anchor_issues(anchor, block_text):
                errors.append(f"{window}: {issue}")
            for issue in support_grounding_issues(detail, anchor):
                errors.append(f"{window}: {issue}")
            continue
        if support == NO_EVIDENCE_TEXT:
            if window_has_usable_speech(block_text):
                errors.append(f"voiced window incorrectly marked as no evidence: {window}")
            continue
        errors.append(f"unsupported evidence cell format: {window}")

    return {"valid": not errors, "errors": errors, "rows": rows}

# ============================================================
# Report prompts
# ============================================================

def resolve_terminology(args):
    values = []
    if getattr(args, "terminology_file", None):
        path = Path(args.terminology_file)
        if not path.exists():
            raise FileNotFoundError(f"terminology file does not exist: {path}")
        values.append(path.read_text(encoding="utf-8-sig").strip())
    for value in getattr(args, "terminology", None) or []:
        if value:
            values.append(value.strip())
    return "\n".join(value for value in values if value)


def build_metadata(args, base_name, duration_seconds):
    return {
        "title": args.title.strip() if args.title else base_name,
        "guest": args.guest.strip() if args.guest else "",
        "host": args.host.strip() if args.host else "",
        "series": args.series.strip() if args.series else "",
        "duration": format_duration(duration_seconds) or "",
        "context_note": args.context_note.strip() if args.context_note else "",
        "terminology": resolve_terminology(args),
        "term_profile": args.term_profile,
        "global_summary": args.global_summary,
        "global_summary_file": args.global_summary_file,
        "transcript_stage": "raw_asr",
    }


def metadata_for_prompt(metadata):
    labels = {
        "title": "标题",
        "guest": "嘉宾",
        "host": "主播",
        "series": "系列",
        "duration": "时长",
        "context_note": "补充说明",
        "terminology": "术语/专有名词参考",
    }
    lines = []
    for key, label in labels.items():
        value = metadata.get(key, "")
        if value:
            lines.append(f"- {label}: {value}")
    return "\n".join(lines) or "- 无额外元信息；只使用文件名、音频时长和转写内容。"


def build_report_header(metadata):
    title = metadata.get("title") or "播客时间线摘要"
    lines = [f"# {title}", ""]

    for key, label in (("guest", "嘉宾"), ("host", "主播"), ("series", "系列"), ("duration", "时长")):
        value = metadata.get(key, "")
        if value:
            lines.append(f"> **{label}**：{value}")
    if metadata.get("context_note"):
        lines.append(f"> **补充说明**：{metadata['context_note']}")
    if len(lines) > 2:
        lines.append("")

    note = (
        "> **转写说明**：本文基于 ASR 分片转写稿经 LLM 校对后整理。"
        "时间点来自分片窗口，非逐句时间戳；校对阶段仅修正标点、断句、明显错别字和专有名词，不做内容压缩。"
    )
    if metadata.get("transcript_stage") == "inline_proofread":
        note = (
            "> **转写说明**：本文基于 ASR 分片转写稿整理，摘要生成时在窗口内部完成 LLM 校对。"
            "时间点来自分片窗口，非逐句时间戳；内联模式不单独生成校对稿。"
        )
    elif metadata.get("transcript_stage") != "calibrated":
        note = (
            "> **转写说明**：本文基于 ASR 分片转写稿整理。"
            "时间点来自分片窗口，非逐句时间戳；正文按每个 transcript 窗口逐段生成并校验，尽量保留原意并对明显转写错误做轻度校正。"
        )

    lines.extend(
        [
            note,
            "",
            "---",
            "",
        ]
    )
    return "\n".join(lines)


def build_proofread_batch_prompt(blocks, metadata, repair=False):
    required_windows = "\n".join(f"- {block['window']}" for block in blocks)
    repair_note = "这是校对缺失窗口修复任务，只输出下面列出的窗口。" if repair else ""

    return f"""请校对以下带时间窗口的 ASR 转写文本，输出校对后的带窗口 transcript。

节目元信息和术语参考（只用于修正专有名词，不要编造内容）：
{metadata_for_prompt(metadata)}

{repair_note}

必须输出的窗口：
{required_windows}

硬性要求：
1. 输出必须保持 `[HH:MM-HH:MM]` 窗口格式，每个窗口一段。
2. 必须严格输出 {len(blocks)} 个窗口，窗口标签必须与“必须输出的窗口”完全一致。
3. 不得合并窗口、跳过窗口、拆分窗口、调换顺序，或新增未列出的窗口。
4. 只能校对窗口内文本：补标点、合理断句、修正明显错别字、英文术语、人名、公司名和 ASR 误识别。
5. 不要总结、不要压缩、不要改写观点、不要新增事实、不要删除实质内容。
6. 多人对话混乱时，只能在文本内部轻度整理称呼和断句；不要凭空添加说话人。
7. 不确定的专有名词保守处理；有术语参考时优先使用参考中的正确写法。
8. 只返回校对后的 transcript，不要解释。

原始 ASR 转写文本：
{blocks_to_transcript(blocks)}
"""


def build_timeline_batch_prompt(blocks, metadata, detailed=False, repair=False, inline_proofread=False):
    required_windows = "\n".join(f"- {block['window']}" for block in blocks)
    detail_instruction = (
        "每节写 2-4 个自然段；如果信息密度高，可写到 5 段。"
        if detailed
        else "每节写 1-3 个自然段。"
    )
    repair_note = "这是缺失窗口修复任务，只输出下面列出的窗口章节。" if repair else ""
    proofread_instruction = (
        "13. 先在每个窗口内部完成校对：修正标点、断句、明显错别字和专有名词；"
        "再基于校对后的含义写摘要，但不要在输出中展示完整校对稿。"
        if inline_proofread
        else "13. 直接基于输入文本生成摘要，不要输出完整 transcript。"
    )

    return f"""请基于以下带时间窗口的 ASR 转写文本，生成逐窗口播客深度解读章节。

节目元信息（只作为背景，不要编造缺失项）：
{metadata_for_prompt(metadata)}

{repair_note}

必须输出的窗口：
{required_windows}

硬性要求：
1. 只输出时间章节正文；不要输出 H1、节目元信息、转写说明或核心观点速览表。
2. 必须严格生成 {len(blocks)} 个二级章节。
3. 每个章节标题必须使用 `## HH:MM-HH:MM 主题`，且 `HH:MM-HH:MM` 必须与“必须输出的窗口”完全一致。
4. 不得合并相邻窗口；不得跳过窗口；不得新增未列出的时间窗口。
5. 如果某个窗口内容很少、噪声多或识别失败，也必须生成对应章节，并说明该窗口限制。
6. 每节概括这一窗口讲了什么、为什么重要、使用了什么例子或论据。{detail_instruction}
7. 提炼“硬核内容”，不要复述章节标题；优先保留机制、因果、数据、案例、对比和边界条件，不要为了凑金句选寒暄、身份介绍、主持人提问、口头填充或残句。
8. 每节正文末尾必须追加且只追加下面两行，键名和顺序不得改变；合并器会将它们转成最终表格并从章节正文移除：
   `> **核心观点**：一句不超过 50 字、可独立成立的完整结论`
   `> **关键论据 / 金句**：论据：具体支撑 <!--依据：“同窗逐字片段”-->` 或 `原话：“完整原句”` 或 `背景：必要背景 <!--依据：“同窗逐字片段”-->` 或 `无可用证据（该窗口无有效转写）`
9. “核心观点”不得照抄标题，不得使用省略号或机械截断，不得写“本节介绍了”等空话。
10. 默认选择“论据”：必须给出本窗口里的具体机制、数据、案例、因果或边界条件，并在同一行末尾附 `<!--依据：“同窗逐字片段”-->`；依据必须逐字存在于该窗口且具体支撑转述，合并器会核验并在渲染时隐藏。`背景` 也必须附同样的同窗依据。只有原话逐字存在于本窗口、15-140 字、语义完整、脱离上下文仍可理解且比转述更有辨识度时，才选择“原话”。
11. “原话”不得跨窗口拼接，不得以逗号或冒号结尾，不得使用无先行词的“这件事/这种可能性/它”，不得选择问题、寒暄、身份介绍、口头脚手架或统一占位；有效语音但只有过渡/背景时用“背景”，只有确实无有效语音时才能用“无可用证据”。两行内容都不得包含 `|`。
12. 对照同窗原文逐项核实数值、单位、百分比与百分点、起止值、增减方向、否定词和人物、机构、模型名。优先保留原单位，不要推算未经原文说明的新数值。论据与背景的逐字依据应包含关键事实和必要的限定词。
{proofread_instruction}

转写文本：
{blocks_to_transcript(blocks)}
"""


def build_timeline_prompt(transcript, metadata, detailed=False):
    blocks = parse_transcript_blocks(transcript)
    return build_timeline_batch_prompt(blocks, metadata, detailed=detailed)

def build_brief_prompt(transcript, metadata, detailed=False):
    detail_instruction = ""
    if detailed:
        detail_instruction = (
            "请生成深度分析版报告，每个主题展开 300-500 字，"
            "包含核心观点、论证过程、具体数据和案例、嘉宾独特视角四个维度。"
        )

    return f"""请基于以下音频/播客转写文本，生成一份结构化总结报告。

节目元信息：
{metadata_for_prompt(metadata)}

{detail_instruction}

报告结构：
1. **内容摘要**（200-500字）：完整覆盖讨论脉络和核心结论
2. **关键主题深度分析**（每个主题 300-500 字）：包含核心观点、论证过程、数据和案例
3. **核心洞察**（5-7 条）：每条附支撑论据和投资/实践启示
4. **内容时间线**（10-13 个节点）：每个节点带 2-3 句要点说明
5. **精彩引用**（4-7 条）：每条附点评
6. **行动建议**（3 条）：可执行的具体建议
7. **关键词标签**：3-5 个核心关键词

转写文本：
{transcript}
"""


def llm_system_message(report_style):
    if report_style == "proofread":
        return (
            "你是一位专业中文 ASR 转写校对编辑。你只修正标点、断句、错别字、"
            "英文术语、人名和公司名；必须保留原意、事实、数字和时间窗口。"
        )
    if report_style == "brief":
        return "你是一位专业中文播客编辑，擅长生成结构化摘要和可执行洞察。"
    return (
        "你是一位专业中文播客编辑，擅长根据带时间窗口的转写稿生成"
        "可读、可追溯、观点密度高的 Markdown 时间线摘要。"
    )


def complete_with_retry(llm_provider, messages, max_tokens, label):
    for attempt in range(MAX_RETRIES):
        try:
            print(f"{label}...", end="", flush=True)
            text = llm_provider.complete(messages, max_tokens=max_tokens)
            print(f" 完成 ({len(text)} 字符)")
            return text
        except Exception as e:
            if attempt == MAX_RETRIES - 1:
                print(f" 失败: {e}")
                raise
            delay = RETRY_BASE_DELAY * (2 ** attempt)
            print(f" 失败，{delay}s 后重试... ({e})")
            time.sleep(delay)


def clean_llm_transcript_output(output):
    text = (output or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].strip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


def collect_proofread_blocks(output, expected_windows):
    blocks = parse_transcript_blocks(clean_llm_transcript_output(output))
    expected_set = set(expected_windows)
    collected = {}
    duplicates = []
    for block in blocks:
        window = block["window"]
        if window in collected:
            duplicates.append(window)
            continue
        if window in expected_set:
            collected[window] = block["text"].strip()
    extras = [block["window"] for block in blocks if block["window"] not in expected_set]
    return collected, duplicates, extras


def proofread_candidate_ok(original_text, candidate_text, min_ratio):
    original = (original_text or "").strip()
    candidate = (candidate_text or "").strip()
    if not candidate:
        return False
    if re.search(r"^##\s+", candidate, flags=re.MULTILINE):
        return False
    original_len = len(original)
    if original_len >= 80 and len(candidate) < original_len * min_ratio:
        return False
    return True


def generate_proofread_batch(llm_provider, blocks, metadata, min_ratio, repair=False, label="校对转写"):
    prompt = build_proofread_batch_prompt(blocks, metadata, repair=repair)
    messages = [
        {"role": "system", "content": llm_system_message("proofread")},
        {"role": "user", "content": prompt},
    ]
    output = complete_with_retry(
        llm_provider,
        messages,
        max_tokens=LLM_MAX_TOKENS_PROOFREAD_BATCH,
        label=label,
    )
    collected, duplicates, extras = collect_proofread_blocks(
        output,
        [block["window"] for block in blocks],
    )
    invalid = [
        block["window"]
        for block in blocks
        if block["window"] in collected
        and not proofread_candidate_ok(block["text"], collected[block["window"]], min_ratio)
    ]
    for window in invalid:
        collected.pop(window, None)
    return collected, duplicates, extras, invalid


def _edit_risks(block, candidate, protected):
    reasons = proofreading_issues(candidate, block["text"])
    for item in protected:
        if item["window"] == block["window"] and "term" in item:
            term = item["term"]
            if candidate.count(term) < block["text"].count(term):
                reasons.append("可能的人名或歧义术语被改写")
                break
    return reasons


def _review_terms_cached(blocks, metadata, review):
    terms, profile = metadata.get("terminology", ""), metadata.get("term_profile", "auto")
    cache = metadata.get("_cache", DISABLED)
    slot = cache.slot("terms", [blocks, terms, profile])
    def valid(data):
        return (isinstance(data, list) and len(data) == 3 and all(isinstance(x, list) for x in data)
                and len(data[0]) == len(blocks) and all(
                    b["window"] == raw["window"] and isinstance(b["text"], str)
                    and not proofreading_issues(b["text"], raw["text"])
                    for b, raw in zip(data[0], blocks)))
    result = slot.load(valid)
    if result is None:
        protected = []
        reviewed, edits = review_terms(blocks, terms, profile, review=protected)
        result = slot.save([reviewed, edits, protected])
    review.extend(result[2])
    return result[0], result[1]


def proofread_blocks_with_repair(llm_provider, blocks, metadata, min_ratio, label="校对转写"):
    """Proofread one independent block group, repairing or falling back per window."""
    terms = metadata.get("terminology", "")
    profile = metadata.get("term_profile", "auto")
    review = metadata.get("_quality_issues", [])
    protected = []
    raw = blocks
    blocks, edits = _review_terms_cached(blocks, metadata, protected)
    review.extend(protected)
    required = {}
    for edit in edits:
        required.setdefault(edit["window"], set()).add(edit["after"])
    cache = metadata.get("_cache", DISABLED)
    slots, resumed, pending = {}, {}, []
    for block, original in zip(blocks, raw):
        window = block["window"]
        slot = cache.slot("proofread", [
            original, build_proofread_batch_prompt([block], metadata), llm_system_message("proofread"),
            profile, min_ratio, LLM_MAX_TOKENS_PROOFREAD_BATCH,
        ], llm_provider)
        slots[window] = slot
        saved = slot.load(lambda text: isinstance(text, str)
                          and proofread_candidate_ok(block["text"], text, min_ratio)
                          and not _edit_risks(block, text, protected)
                          and all(term in text for term in required.get(window, ())))
        if saved is None:
            pending.append(block)
        else:
            resumed[window] = saved
    if not pending:
        return [dict(b, text=resumed[b["window"]]) for b in blocks]
    collected, duplicates, extras, invalid = generate_proofread_batch(
        llm_provider,
        pending,
        metadata,
        min_ratio=min_ratio,
        repair=False,
        label=label,
    )
    if duplicates:
        print(f"  警告: {label} 输出重复窗口，已保留首次出现: {', '.join(duplicates)}")
    if extras:
        print(f"  警告: {label} 输出额外窗口，已忽略: {', '.join(extras)}")
    if invalid:
        print(f"  警告: {label} 输出过短或格式异常，将逐窗口修复: {', '.join(invalid)}")

    fallback_windows = []
    # Save good windows before attempting any repair that might fail mid-batch.
    for block in sorted(pending, key=lambda b: b["window"] not in collected):
        window = block["window"]
        if window not in collected:
            repaired, repair_duplicates, repair_extras, repair_invalid = generate_proofread_batch(
                llm_provider, [block], metadata, min_ratio=min_ratio, repair=True, label=f"{label} 修复 {window}",
            )
            if repair_duplicates:
                print(f"  警告: 修复窗口 {window} 输出重复窗口: {', '.join(repair_duplicates)}")
            if repair_extras:
                print(f"  警告: 修复窗口 {window} 输出额外窗口，已忽略: {', '.join(repair_extras)}")
            if window in repaired and window not in repair_invalid:
                collected[window] = repaired[window]
        candidate = collected.get(window, "")
        candidate = review_terms([dict(block, text=candidate)], terms, profile)[0][0]["text"]
        reasons = _edit_risks(block, candidate, protected)
        if not proofread_candidate_ok(block["text"], candidate, min_ratio):
            reasons.append("校对结果缺失、过短或格式异常")
        if any(term not in candidate for term in required.get(window, ())):
            reasons.append("校对丢失已确认术语")
        if reasons or not window_has_usable_speech(block["text"]):
            if reasons and window_has_usable_speech(block["text"]):
                review.append({"stage": "proofread", "window": window, "action": "保留预校稿",
                               "reason": "、".join(reasons)})
            fallback_windows.append(window)
            candidate = block["text"]
        else:
            slots[window].save(candidate.strip())
        resumed[window] = candidate.strip() or block["text"].strip()

    if fallback_windows:
        print("以下窗口保留校对前的术语预校文本: " + ", ".join(fallback_windows))
    return [dict(block, text=resumed[block["window"]]) for block in blocks]


def proofread_transcript(
    llm_provider,
    transcript,
    metadata,
    batch_size=DEFAULT_PROOFREAD_BATCH_SIZE,
    min_ratio=DEFAULT_PROOFREAD_MIN_RATIO,
    concurrency=1,
):
    blocks = parse_transcript_blocks(transcript)
    if not blocks:
        raise RuntimeError("校对需要带 `[HH:MM-HH:MM]` 的 transcript。")

    print(f"检测到 {len(blocks)} 个 transcript 窗口；按每批 {batch_size} 个窗口校对。")
    batches = list(chunk_list(blocks, batch_size))
    total_batches = len(batches)

    def proofread_batch(job):
        batch_index, batch = job
        first_window = batch[0]["window"]
        last_window = batch[-1]["window"]
        return proofread_blocks_with_repair(
            llm_provider,
            batch,
            metadata,
            min_ratio=min_ratio,
            label=f"校对转写批次 {batch_index}/{total_batches} ({first_window} 到 {last_window})",
        )

    jobs = list(enumerate(batches, start=1))
    batch_results = ordered_parallel_map(proofread_batch, jobs, max_workers=concurrency)
    final_blocks = [block for batch in batch_results for block in batch]

    calibrated = blocks_to_transcript(final_blocks)
    expected_windows = [block["window"] for block in blocks]
    final_windows = [block["window"] for block in parse_transcript_blocks(calibrated)]
    if final_windows != expected_windows:
        raise RuntimeError("校对后 transcript 窗口校验失败。")

    print(f"校对完成: {len(blocks)} 个窗口，输出 {len(calibrated)} 字符。")
    return calibrated


def generate_brief_report(llm_provider, transcript, metadata, detailed=False):
    prompt = build_brief_prompt(transcript, metadata, detailed)
    messages = [
        {"role": "system", "content": llm_system_message("brief")},
        {"role": "user", "content": prompt},
    ]
    slot = metadata.get("_cache", DISABLED).slot("brief", [messages, detailed], llm_provider)
    saved = slot.load(lambda value: isinstance(value, str) and value.strip())
    if saved:
        return saved
    result = complete_with_retry(
        llm_provider,
        messages,
        max_tokens=LLM_MAX_TOKENS_STANDARD if not detailed else LLM_MAX_TOKENS_TIMELINE_BATCH,
        label="生成 brief 报告",
    )
    return slot.save(result) if result.strip() else result


def collect_sections_from_output(output, expected_windows):
    sections, duplicates = split_report_sections(output)
    expected_set = set(expected_windows)
    collected = {
        window: section
        for window, section in sections.items()
        if window in expected_set
    }
    extras = [window for window in sections if window not in expected_set]
    return collected, duplicates, extras


def generate_timeline_batch(
    llm_provider,
    blocks,
    metadata,
    detailed=False,
    repair=False,
    label="生成时间章节",
    inline_proofread=False,
):
    cache = metadata.get("_cache", DISABLED)
    slots, resumed, pending = {}, {}, []
    for block in blocks:
        window = block["window"]
        slot = cache.slot("timeline", [
            build_timeline_batch_prompt([block], metadata, detailed=detailed, inline_proofread=inline_proofread),
            llm_system_message("timeline"), LLM_MAX_TOKENS_TIMELINE_BATCH,
        ], llm_provider)
        slots[window] = slot
        saved = slot.load(lambda section: isinstance(section, str)
                          and extract_time_sections(section) == [window]
                          and not validate_section_row_metadata(block, section))
        if saved is None:
            pending.append(block)
        else:
            resumed[window] = saved
    if not pending:
        return resumed, [], []
    prompt = build_timeline_batch_prompt(
        pending,
        metadata,
        detailed=detailed,
        repair=repair,
        inline_proofread=inline_proofread,
    )
    messages = [
        {"role": "system", "content": llm_system_message("timeline")},
        {"role": "user", "content": prompt},
    ]
    output = complete_with_retry(
        llm_provider,
        messages,
        max_tokens=LLM_MAX_TOKENS_TIMELINE_BATCH,
        label=label,
    )
    sections, duplicates, extras = collect_sections_from_output(output, [b["window"] for b in pending])
    for block in pending:
        window = block["window"]
        if window in sections and not validate_section_row_metadata(block, sections[window]):
            slots[window].save(sections[window])
    return {**resumed, **sections}, duplicates, extras


def repair_missing_sections(
    llm_provider,
    missing_windows,
    blocks_by_window,
    metadata,
    detailed=False,
    inline_proofread=False,
):
    repaired = {}
    for window in missing_windows:
        block = blocks_by_window[window]
        sections, duplicates, extras = generate_timeline_batch(
            llm_provider,
            [block],
            metadata,
            detailed=detailed,
            repair=True,
            label=f"修复缺失窗口 {window}",
            inline_proofread=inline_proofread,
        )
        if duplicates:
            print(f"  警告: 修复窗口 {window} 输出重复章节: {', '.join(duplicates)}")
        if extras:
            print(f"  警告: 修复窗口 {window} 输出额外章节，已忽略: {', '.join(extras)}")
        if window in sections:
            repaired[window] = sections[window]
    return repaired


def generate_timeline_sections(
    llm_provider,
    blocks,
    metadata,
    batch_size,
    detailed=False,
    concurrency=1,
    inline_proofread=False,
):
    sections_by_window = {}
    batches = list(chunk_list(blocks, batch_size))
    total_batches = len(batches)

    def generate_batch(job):
        batch_index, batch = job
        first_window = batch[0]["window"]
        last_window = batch[-1]["window"]
        sections, duplicates, extras = generate_timeline_batch(
            llm_provider,
            batch,
            metadata,
            detailed=detailed,
            repair=False,
            label=f"生成时间章节批次 {batch_index}/{total_batches} ({first_window} 到 {last_window})",
            inline_proofread=inline_proofread,
        )
        if duplicates:
            print(f"  警告: 批次 {batch_index} 输出重复章节，已保留首次出现: {', '.join(duplicates)}")
        if extras:
            print(f"  警告: 批次 {batch_index} 输出额外章节，已忽略: {', '.join(extras)}")
        return sections

    jobs = list(enumerate(batches, start=1))
    batch_results = ordered_parallel_map(generate_batch, jobs, max_workers=concurrency)
    for sections in batch_results:
        sections_by_window.update(sections)

    validation = validate_section_map(blocks, sections_by_window)
    repair_set = set(validation["missing"]) | set(validation["invalid_row_metadata"])
    repair_windows = [block["window"] for block in blocks if block["window"] in repair_set]
    if repair_windows:
        print(
            f"发现缺失或证据元数据不合格的窗口 {len(repair_windows)} 个，"
            "开始只重跑这些窗口。"
        )
        blocks_by_window = {block["window"]: block for block in blocks}
        repaired = repair_missing_sections(
            llm_provider,
            repair_windows,
            blocks_by_window,
            metadata,
            detailed=detailed,
            inline_proofread=inline_proofread,
        )
        sections_by_window.update(repaired)

    final_validation = validate_section_map(blocks, sections_by_window)
    if final_validation["missing"] or final_validation["invalid_row_metadata"]:
        details = []
        if final_validation["missing"]:
            details.append("缺失窗口: " + ", ".join(final_validation["missing"]))
        if final_validation["invalid_row_metadata"]:
            details.append(
                "证据元数据不合格: "
                + "; ".join(
                    f"{window} ({', '.join(issues)})"
                    for window, issues in final_validation["invalid_row_metadata"].items()
                )
            )
        raise RuntimeError("报告章节校验失败，" + "；".join(details))

    ordered_sections = [sections_by_window[block["window"]].strip() for block in blocks]
    return "\n\n".join(ordered_sections), sections_by_window


def generate_core_table(llm_provider, body, blocks, sections_by_window, metadata):
    # Each batch already saw the exact transcript window and emitted row metadata.
    # Render locally so long reports do not need a lossy full-report LLM call.
    _ = (llm_provider, body, metadata)
    table = fallback_core_table(blocks, sections_by_window)
    validation = validate_core_table(blocks, table)
    if not validation["valid"]:
        raise RuntimeError("核心观点速览表生成失败: " + "；".join(validation["errors"]))
    return table


def build_timeline_report_from_sections(llm_provider, blocks, sections_by_window, metadata):
    section_validation = validate_section_map(blocks, sections_by_window)
    if section_validation["missing"] or section_validation["invalid_row_metadata"]:
        raise RuntimeError(
            "报告章节或证据元数据校验失败: "
            + json.dumps(section_validation, ensure_ascii=False)
        )

    body = "\n\n".join(
        strip_timeline_row_metadata(sections_by_window[block["window"]])
        for block in blocks
    )
    table = generate_core_table(llm_provider, body, blocks, sections_by_window, metadata)
    report = "\n".join([build_report_header(metadata).rstrip(), body.rstrip(), "", table.rstrip(), ""])

    validation = validate_timeline_report(blocks, report)
    if (
        validation["missing"]
        or validation["extra"]
        or validation["duplicates"]
        or not validation["has_core_table"]
        or not validation["core_table_valid"]
    ):
        details = []
        if validation["missing"]:
            details.append("缺失窗口: " + ", ".join(validation["missing"]))
        if validation["extra"]:
            details.append("额外窗口: " + ", ".join(validation["extra"]))
        if validation["duplicates"]:
            details.append("重复窗口: " + ", ".join(validation["duplicates"]))
        if not validation["has_core_table"]:
            details.append("缺少核心观点速览表")
        elif not validation["core_table_valid"]:
            details.append("核心观点速览表不合格: " + ", ".join(validation["core_table"]["errors"]))
        raise RuntimeError("报告校验失败: " + "；".join(details))

    print(
        f"报告校验通过: transcript 窗口 {validation['expected_count']} 个，"
        f"报告时间章节 {validation['found_count']} 个。"
    )
    return global_summary.enrich(
        report, blocks, validation["core_table"]["rows"], metadata, provider=llm_provider
    )


def generate_timeline_report(
    llm_provider,
    transcript,
    metadata,
    batch_size,
    detailed=False,
    concurrency=1,
    inline_proofread=False,
):
    blocks = parse_transcript_blocks(transcript)
    if not blocks:
        raise RuntimeError("timeline 报告需要带 `[HH:MM-HH:MM]` 的 transcript。")

    print(f"检测到 {len(blocks)} 个 transcript 窗口；按每批 {batch_size} 个窗口生成。")
    _body, sections_by_window = generate_timeline_sections(
        llm_provider,
        blocks,
        metadata,
        batch_size=batch_size,
        detailed=detailed,
        concurrency=concurrency,
        inline_proofread=inline_proofread,
    )
    return build_timeline_report_from_sections(
        llm_provider,
        blocks,
        sections_by_window,
        metadata,
    )


def generate_timeline_outputs(
    llm_provider,
    transcript,
    metadata,
    proofread_mode,
    proofread_batch_size,
    proofread_min_ratio,
    timeline_batch_size,
    detailed=False,
    concurrency=1,
):
    """Generate timeline outputs using separate pipelined, inline, or skip mode."""
    if proofread_mode not in {"separate", "inline", "skip"}:
        raise ValueError(f"不支持的校对模式: {proofread_mode}")

    blocks = parse_transcript_blocks(transcript)
    if not blocks:
        raise RuntimeError("timeline 报告需要带 `[HH:MM-HH:MM]` 的 transcript。")

    report_metadata = dict(metadata)
    if proofread_mode != "separate":
        if proofread_mode == "inline":
            report_metadata["transcript_stage"] = "inline_proofread"
        elif report_metadata.get("transcript_stage") != "calibrated":
            report_metadata["transcript_stage"] = "raw_asr"
        report = generate_timeline_report(
            llm_provider,
            transcript,
            report_metadata,
            batch_size=timeline_batch_size,
            detailed=detailed,
            concurrency=concurrency,
            inline_proofread=(proofread_mode == "inline"),
        )
        return None, report

    report_metadata["transcript_stage"] = "calibrated"
    timeline_batches = list(chunk_list(blocks, timeline_batch_size))
    total_batches = len(timeline_batches)
    print(
        f"检测到 {len(blocks)} 个 transcript 窗口；"
        f"启动校对→摘要流水线，每批 {timeline_batch_size} 个窗口，并发 {min(concurrency, total_batches)}。"
    )

    def generate_pipeline_batch(job):
        batch_index, batch = job
        calibrated_batch = []
        proofread_batches = list(chunk_list(batch, proofread_batch_size))
        for proofread_index, proofread_batch in enumerate(proofread_batches, start=1):
            calibrated_batch.extend(
                proofread_blocks_with_repair(
                    llm_provider,
                    proofread_batch,
                    report_metadata,
                    min_ratio=proofread_min_ratio,
                    label=(
                        f"流水线批次 {batch_index}/{total_batches} 校对 "
                        f"{proofread_index}/{len(proofread_batches)}"
                    ),
                )
            )

        first_window = calibrated_batch[0]["window"]
        last_window = calibrated_batch[-1]["window"]
        sections, duplicates, extras = generate_timeline_batch(
            llm_provider,
            calibrated_batch,
            report_metadata,
            detailed=detailed,
            repair=False,
            label=(
                f"流水线批次 {batch_index}/{total_batches} 生成时间章节 "
                f"({first_window} 到 {last_window})"
            ),
        )
        if duplicates:
            print(f"  警告: 流水线批次 {batch_index} 输出重复章节，已保留首次出现: {', '.join(duplicates)}")
        if extras:
            print(f"  警告: 流水线批次 {batch_index} 输出额外章节，已忽略: {', '.join(extras)}")

        validation = validate_section_map(calibrated_batch, sections)
        repair_set = set(validation["missing"]) | set(validation["invalid_row_metadata"])
        repair_windows = [
            block["window"]
            for block in calibrated_batch
            if block["window"] in repair_set
        ]
        if repair_windows:
            blocks_by_window = {block["window"]: block for block in calibrated_batch}
            sections.update(
                repair_missing_sections(
                    llm_provider,
                    repair_windows,
                    blocks_by_window,
                    report_metadata,
                    detailed=detailed,
                )
            )
        final_validation = validate_section_map(calibrated_batch, sections)
        if final_validation["missing"] or final_validation["invalid_row_metadata"]:
            raise RuntimeError(
                "报告章节校验失败: "
                + json.dumps(final_validation, ensure_ascii=False)
            )
        return calibrated_batch, sections

    jobs = list(enumerate(timeline_batches, start=1))
    pipeline_results = ordered_parallel_map(
        generate_pipeline_batch,
        jobs,
        max_workers=concurrency,
    )
    calibrated_blocks = []
    sections_by_window = {}
    for calibrated_batch, sections in pipeline_results:
        calibrated_blocks.extend(calibrated_batch)
        sections_by_window.update(sections)

    expected_windows = [block["window"] for block in blocks]
    calibrated_windows = [block["window"] for block in calibrated_blocks]
    if calibrated_windows != expected_windows:
        raise RuntimeError("校对后 transcript 窗口校验失败。")

    calibrated_transcript = blocks_to_transcript(calibrated_blocks)
    report = build_timeline_report_from_sections(
        llm_provider,
        calibrated_blocks,
        sections_by_window,
        report_metadata,
    )
    return calibrated_transcript, report


def generate_report(llm_provider, transcript, metadata, report_style="timeline", detailed=False, batch_size=DEFAULT_TIMELINE_BATCH_SIZE, concurrency=1):
    if report_style == "brief":
        return generate_brief_report(llm_provider, transcript, metadata, detailed=detailed)
    return generate_timeline_report(
        llm_provider,
        transcript,
        metadata,
        batch_size=batch_size,
        detailed=detailed,
        concurrency=concurrency,
    )


# ============================================================
# IDE/manual summary workflow
# ============================================================

def prompt_filename(index, batch):
    first_window = batch[0]["window"].replace(":", "-")
    last_window = batch[-1]["window"].replace(":", "-")
    return f"batch_{index:03d}_{first_window}_{last_window}.prompt.md"


def section_filename(index, batch):
    first_window = batch[0]["window"].replace(":", "-")
    last_window = batch[-1]["window"].replace(":", "-")
    return f"batch_{index:03d}_{first_window}_{last_window}.md"


def export_ide_prompts(
    transcript,
    metadata,
    output_dir,
    base_name,
    batch_size,
    detailed=False,
    prompt_dir=None,
    transcript_path=None,
):
    blocks = parse_transcript_blocks(transcript)
    if not blocks:
        raise RuntimeError("导出 IDE prompts 需要带 `[HH:MM-HH:MM]` 的 transcript。")

    root = Path(prompt_dir) if prompt_dir else Path(output_dir) / f"{base_name}_ide_prompts"
    prompts_dir = root / "prompts"
    sections_dir = root / "sections"
    prompts_dir.mkdir(parents=True, exist_ok=True)
    sections_dir.mkdir(parents=True, exist_ok=True)

    batches = list(chunk_list(blocks, batch_size))
    fingerprint = digest([blocks, batch_size, detailed, metadata_for_prompt(metadata)])
    manifest_path = root / "manifest.json"
    if manifest_path.is_file():
        previous = json.loads(manifest_path.read_text(encoding="utf-8"))
        if previous.get("source") != fingerprint and any(sections_dir.iterdir()):
            raise ValueError("现有 IDE 章节与本次输入或设置不匹配，请指定新的 --ide-prompts-dir。")
    manifest = {
        "version": 2,
        "source": fingerprint,
        "blocks_sha256": digest(blocks),
        "base_name": base_name,
        "batch_size": batch_size,
        "window_count": len(blocks),
        "transcript_input": str(transcript_path) if transcript_path else None,
        "batches": [],
    }

    for index, batch in enumerate(batches, start=1):
        prompt_name = prompt_filename(index, batch)
        section_name = section_filename(index, batch)
        prompt_text = build_timeline_batch_prompt(
            batch,
            metadata,
            detailed=detailed,
            repair=False,
            inline_proofread=True,
        )
        full_prompt = (
            "# IDE Timeline Batch Prompt\n\n"
            f"- Batch: {index}/{len(batches)}\n"
            f"- Required output file: `sections/{section_name}`\n"
            "- Paste the prompt below into the current IDE model.\n"
            "- First proofread each ASR window internally, then summarize from the proofread meaning.\n"
            "- Save only the model's Markdown section output into the required output file.\n"
            "- Preserve the required `核心观点` and `关键论据 / 金句` blockquote lines in every section.\n"
            "- Do not add H1 title, program metadata, transcription note, or core table.\n\n"
            "---\n\n"
            f"{prompt_text}"
        )
        _atomic_write_text(prompts_dir / prompt_name, full_prompt)
        status = "pending"
        result_file = sections_dir / section_name
        if result_file.is_file():
            existing, duplicates = split_report_sections(result_file.read_text(encoding="utf-8"))
            check = validate_section_map(batch, existing)
            status = ("review" if duplicates or check["missing"] or check["extra"]
                      or check["invalid_row_metadata"] else "validated")
        manifest["batches"].append({
            "index": index,
            "status": status,
            "windows": [block["window"] for block in batch],
            "prompt": f"prompts/{prompt_name}",
            "section_output": f"sections/{section_name}",
        })

    merge_transcript = str(transcript_path) if transcript_path else f"{base_name}_转写.txt"
    if metadata.get("global_summary", "auto") == "auto":
        (root / "global_summary.prompt.md").write_text(
            global_summary.CONTRACT + "\n超长访谈请先合并章节，按 sections/summary_levels/ 中的提示逐层保存结果并重复合并。"
            "常规访谈读取全部校对稿及 sections/ 下按时间排序的批次，"
            "将综合结果保存为 sections/global_summary.json。\n", encoding="utf-8"
        )
        manifest["global_summary_prompt"] = "global_summary.prompt.md"
    readme = f"""# IDE Manual Summary Workflow

This directory contains batched prompts for using the current IDE model as the summarizer.

## Steps

1. Open each file in `prompts/`.
2. Paste the prompt into the current IDE model. The prompt requires the model to proofread each ASR window internally before summarizing.
3. Save the model output to the matching file path under `sections/`.
4. When present, follow global_summary.prompt.md after reading all windows. Save the JSON in sections/global_summary.json.
5. Merge and validate the final report with:

```bash
python scripts/mimo_podcast_tool.py --transcript-input "{merge_transcript}" --manual-sections-dir "{sections_dir}" --output-dir "{output_dir}"
```

## Contract

- Each prompt lists exact required windows.
- Each prompt must proofread ASR text inside each window before producing the section summary.
- Each output file must contain only `## HH:MM-HH:MM 主题` sections.
- Every section must end with the exact `核心观点` and `关键论据 / 金句` blockquote keys required by its prompt.
- Do not merge, skip, or invent windows.
- The script removes those row-metadata lines from the body, renders the core table locally, rejects missing or ungrounded rows, and validates before writing.
"""
    (root / "README.md").write_text(readme, encoding="utf-8")
    _atomic_write_text(manifest_path, json.dumps(manifest, ensure_ascii=False, indent=2))
    return root


def load_manual_sections(sections_dir, expected_windows):
    sections_dir = Path(sections_dir)
    if not sections_dir.exists():
        raise FileNotFoundError(f"manual sections directory does not exist: {sections_dir}")

    files = sorted(
        path for path in sections_dir.glob("*.md")
        if not path.name.lower().endswith(".prompt.md")
    )
    if not files:
        raise FileNotFoundError(f"manual sections directory has no .md outputs: {sections_dir}")

    combined = "\n\n".join(path.read_text(encoding="utf-8") for path in files)
    sections_by_window, duplicates = split_report_sections(combined)
    expected_set = set(expected_windows)
    extras = [window for window in sections_by_window if window not in expected_set]
    for window in extras:
        sections_by_window.pop(window, None)
    return sections_by_window, duplicates, extras, files


def generate_manual_report(transcript, metadata, sections_dir):
    blocks = parse_transcript_blocks(transcript)
    manifest_path = Path(sections_dir).parent / "manifest.json"
    if Path(sections_dir).name == "sections" and manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if "blocks_sha256" in manifest and manifest["blocks_sha256"] != digest(blocks):
            raise ValueError("IDE 章节对应的转写已改变，请重新导出并核对。")
    if not blocks:
        raise RuntimeError("manual merge 需要带 `[HH:MM-HH:MM]` 的 transcript。")

    expected_windows = [block["window"] for block in blocks]
    sections_by_window, duplicates, extras, files = load_manual_sections(sections_dir, expected_windows)
    if duplicates:
        raise RuntimeError("手动章节输出包含重复窗口: " + ", ".join(duplicates))
    if extras:
        print("警告: 手动章节输出包含 transcript 不存在的窗口，已忽略: " + ", ".join(extras))

    validation = validate_section_map(blocks, sections_by_window)
    if validation["missing"] or validation["invalid_row_metadata"]:
        details = []
        if validation["missing"]:
            details.append("缺失窗口: " + ", ".join(validation["missing"]))
        if validation["invalid_row_metadata"]:
            details.append(
                "证据元数据不合格: "
                + "; ".join(
                    f"{window} ({', '.join(issues)})"
                    for window, issues in validation["invalid_row_metadata"].items()
                )
            )
        raise RuntimeError(
            "手动章节输出校验失败: "
            + "；".join(details)
            + f"。请修复后重新运行。已读取 {len(files)} 个文件。"
        )

    body = "\n\n".join(
        strip_timeline_row_metadata(sections_by_window[block["window"]])
        for block in blocks
    )
    table = fallback_core_table(blocks, sections_by_window)
    report = "\n".join([build_report_header(metadata).rstrip(), body.rstrip(), "", table.rstrip(), ""])

    final_validation = validate_timeline_report(blocks, report)
    if (
        final_validation["missing"]
        or final_validation["extra"]
        or final_validation["duplicates"]
        or not final_validation["has_core_table"]
        or not final_validation["core_table_valid"]
    ):
        raise RuntimeError(f"手动报告校验失败: {final_validation}")

    print(
        f"手动报告校验通过: transcript 窗口 {final_validation['expected_count']} 个，"
        f"报告时间章节 {final_validation['found_count']} 个。"
    )
    return global_summary.enrich(
        report, blocks, final_validation["core_table"]["rows"], metadata, sections_dir=sections_dir
    )


# ============================================================
# CLI
# ============================================================

def parse_args():
    parser = argparse.ArgumentParser(
        description="音频转写与时间线播客摘要工具（ASR API 必需或使用已有 transcript；LLM API 可选）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  # MiMo ASR 转写，后续由当前 IDE/Agent 模型总结
  python mimo_podcast_tool.py podcast.mp3 --transcribe-only --api-key "tp-xxxx"

  # 阿里 Qwen ASR 转写，后续由当前 IDE/Agent 模型总结
  python mimo_podcast_tool.py podcast.mp3 --transcribe-only --asr-provider aliyun-qwen --asr-api-key "sk-..."

  # 阿里 Fun-ASR-Flash 同步转写（单片最长 5 分钟，工具默认按 3 分钟分片）
  python mimo_podcast_tool.py podcast.mp3 --transcribe-only --asr-provider aliyun-funasr-flash --asr-api-key "sk-..."

  # 阶跃星辰 Step Plan ASR 转写（订阅额度使用专属 /step_plan/v1 路径）
  python mimo_podcast_tool.py podcast.mp3 --transcribe-only --asr-provider stepfun --stepfun-plan --asr-api-key "..."

  # B站 URL：优先用 BBDown 下载音频；受限内容可提供 B站 cookie
  python mimo_podcast_tool.py "https://www.bilibili.com/video/BV..." --transcribe-only --api-key "tp-..." --bilibili-cookie "SESSDATA=..."

  # 已有 transcript，合并 Agent 生成的章节
  python mimo_podcast_tool.py --transcript-input podcast_转写.txt --manual-sections-dir podcast_agent_sections

  # 明确使用 API LLM 总结：默认先 LLM 校对 transcript，再生成报告
  python mimo_podcast_tool.py podcast.mp3 --asr-provider mimo --api-key "tp-xxxx" --llm-provider kimi --llm-api-key "sk-..."
  python mimo_podcast_tool.py --transcript-input podcast_转写.txt --llm-provider openai-compatible --llm-base-url "https://..." --llm-model "model" --llm-api-key "sk-..."

  # 只生成校对稿，不生成总结报告
  python mimo_podcast_tool.py --transcript-input podcast_转写.txt --proofread-only --llm-provider kimi --llm-api-key "sk-..."

  # 手动 fallback：导出 prompts 后再合并 sections
  python mimo_podcast_tool.py --transcript-input podcast_转写.txt --export-ide-prompts
  python mimo_podcast_tool.py --transcript-input podcast_转写.txt --manual-sections-dir podcast_ide_prompts/sections
        """,
    )
    parser.add_argument("input", nargs="?", help="音频/视频文件路径或 URL；使用 --transcript-input 时可省略")
    parser.add_argument("--self-test", action="store_true", help="运行本地纯函数自检，不调用任何外部 API")
    parser.add_argument("--no-resume", action="store_true", help="本次不读取或写入自动断点，可能重复计费")
    parser.add_argument(
        "--transcribe-only",
        action="store_true",
        help="只转写并保存带时间窗口 transcript，不调用 LLM 生成报告",
    )
    parser.add_argument(
        "--proofread-only",
        action="store_true",
        help="只用 LLM 校对带时间窗口 transcript 并保存 `_校对.txt`，不生成总结报告",
    )
    parser.add_argument(
        "--no-proofread",
        action="store_true",
        help="兼容参数，等价于 --proofread-mode skip",
    )
    parser.add_argument(
        "--proofread-mode",
        choices=["separate", "inline", "skip"],
        help=(
            "校对模式：separate=分批校对后立即摘要并保存校对稿；"
            "inline=在摘要调用内校对且不保存校对稿；skip=跳过校对。"
            "默认对原始稿使用 separate，对 `_校对`/`_calibrated` 输入使用 skip"
        ),
    )
    parser.add_argument(
        "--transcript-input",
        help="读取已有带 `[HH:MM-HH:MM]` 窗口的转写文本并跳过 ASR",
    )
    parser.add_argument("--original-transcript", help="为已有校对稿提供原始转写，逐窗核对事实后再生成报告")
    parser.add_argument(
        "--export-ide-prompts",
        action="store_true",
        help="导出逐窗口分批 prompts，供当前 IDE 模型生成章节；不调用 LLM API",
    )
    parser.add_argument(
        "--ide-prompts-dir",
        help="导出 IDE prompts 的目录；默认写入 output-dir 下的 `{base_name}_ide_prompts`",
    )
    parser.add_argument(
        "--manual-sections-dir",
        help="读取 IDE 模型已生成的分批章节 .md 文件，合并并校验成最终 timeline 报告；不调用 LLM API",
    )
    parser.add_argument(
        "--visual-report-input",
        help="Existing validated timeline Markdown used by manual visual workflows",
    )
    parser.add_argument(
        "--export-visual-prompts",
        action="store_true",
        help="Export JSON-only visual batch prompts without calling an LLM API",
    )
    parser.add_argument(
        "--prepare-visual-synthesis",
        action="store_true",
        help="Validate manual visual batch JSON and prepare the final synthesis prompt",
    )
    parser.add_argument(
        "--visual-prompts-dir",
        help="Visual prompt workflow directory used by prepare mode",
    )
    parser.add_argument(
        "--manual-visual-dir",
        help="Visual workflow directory containing manifest.json to validate and render",
    )
    parser.add_argument(
        "--visual-source-url",
        help="Trusted original HTTP/HTTPS video URL for manual visual rendering",
    )
    parser.add_argument(
        "--visual-video-input",
        help="Trusted local source video for manual representative-frame extraction",
    )
    parser.add_argument("--bbdown-path", default=os.environ.get("BBDOWN_PATH"), help="BBDown 可执行文件路径，也可用 BBDOWN_PATH")
    parser.add_argument("--bbdown-timeout", type=positive_int, default=int_env("BBDOWN_TIMEOUT", 300), help="BBDown 下载超时秒数（默认: 300）")
    parser.add_argument(
        "--bbdown-auto-install",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="缺少 BBDown 时自动下载并校验固定版本 1.6.3（默认开启）",
    )
    parser.add_argument("--bilibili-cookie", default=os.environ.get("BILIBILI_COOKIE"), help="B站 Cookie 字符串，例如 SESSDATA=...；通过 BBDown -c 传入")
    parser.add_argument("--bilibili-cookie-file", default=os.environ.get("BILIBILI_COOKIE_FILE"), help="包含一整行 B站 Cookie 字符串的文本文件")
    parser.add_argument("--ytdlp-cookies", default=os.environ.get("YTDLP_COOKIES"), help="yt-dlp Netscape cookies 文件路径")
    parser.add_argument("--ytdlp-cookies-from-browser", default=os.environ.get("YTDLP_COOKIES_FROM_BROWSER"), help="传给 yt-dlp --cookies-from-browser 的浏览器说明，例如 chrome")
    parser.add_argument(
        "--api-key",
        default=os.environ.get("MIMO_API_KEY"),
        help="MiMo Token Plan API Key（默认读取 MIMO_API_KEY 环境变量）",
    )
    parser.add_argument(
        "--base-url",
        default=DEFAULT_BASE_URL,
        help=f"MiMo API Base URL（默认: {DEFAULT_BASE_URL}）",
    )
    parser.add_argument(
        "--asr-provider",
        choices=["mimo", "aliyun-qwen", "aliyun-funasr-flash", "stepfun", "tencent"],
        default="mimo",
        help="ASR provider（默认: mimo；可选 aliyun-qwen、aliyun-funasr-flash、stepfun、tencent）",
    )
    parser.add_argument(
        "--forget-asr-credentials",
        action="store_true",
        help="删除所选 ASR provider 的本机凭据缓存后退出",
    )
    parser.add_argument("--asr-api-key", default=os.environ.get("ASR_API_KEY"), help="ASR provider API Key")
    parser.add_argument("--asr-base-url", default=os.environ.get("ASR_BASE_URL"), help="ASR provider Base URL")
    parser.add_argument(
        "--asr-model",
        help="ASR 模型或腾讯 EngineModelType；未提供时按 provider 默认值",
    )
    parser.add_argument(
        "--stepfun-plan",
        action="store_true",
        help="阶跃星辰 ASR 使用 Step Plan 专属 /step_plan/v1 路径；未指定时使用普通 /v1 路径",
    )
    parser.add_argument(
        "--stepfun-language",
        help="阶跃星辰 ASR language，例如 zh；未提供时交由模型自动识别",
    )
    parser.add_argument(
        "--stepfun-timeout",
        type=positive_int,
        default=int_env("STEPFUN_ASR_TIMEOUT", 120),
        help="阶跃星辰 SSE ASR 单片请求超时秒数（默认: 120）",
    )
    parser.add_argument("--tencent-secret-id", default=os.environ.get("TENCENTCLOUD_SECRET_ID"), help="腾讯云 SecretId")
    parser.add_argument("--tencent-secret-key", default=os.environ.get("TENCENTCLOUD_SECRET_KEY"), help="腾讯云 SecretKey")
    parser.add_argument("--tencent-region", default=os.environ.get("TENCENTCLOUD_REGION"), help="腾讯云 ASR region")
    parser.add_argument("--tencent-engine-model-type", help="腾讯云 ASR EngineModelType，例如 16k_zh")
    parser.add_argument("--tencent-res-text-format", type=int, default=0, help="腾讯云 ASR ResTextFormat（默认: 0）")
    parser.add_argument("--tencent-poll-interval", type=positive_int, default=3, help="腾讯云 ASR 轮询间隔秒数（默认: 3）")
    parser.add_argument("--tencent-max-polls", type=positive_int, default=120, help="腾讯云 ASR 最大轮询次数（默认: 120）")
    parser.add_argument(
        "--llm-provider",
        choices=["mimo", "openai-compatible", "aliyun", "tencent", "zhipu", "kimi", "minimax"],
        default="mimo",
        help="LLM provider。非 mimo provider 按 OpenAI-compatible 方式调用，并需要 --llm-base-url/--llm-model/--llm-api-key。",
    )
    parser.add_argument("--llm-api-key", default=os.environ.get("LLM_API_KEY"), help="LLM provider API Key")
    parser.add_argument("--llm-base-url", default=os.environ.get("LLM_BASE_URL"), help="LLM provider Base URL")
    parser.add_argument("--llm-model", default=os.environ.get("LLM_MODEL"), help="LLM 模型名")
    parser.add_argument(
        "--segment-minutes",
        type=positive_int,
        default=DEFAULT_SEGMENT_MINUTES,
        help=f"ASR 分片分钟数，也决定报告时间窗口精度（默认: {DEFAULT_SEGMENT_MINUTES}）",
    )
    parser.add_argument(
        "--timeline-batch-size",
        type=positive_int,
        default=DEFAULT_TIMELINE_BATCH_SIZE,
        help=f"timeline 报告每批生成的窗口数（默认: {DEFAULT_TIMELINE_BATCH_SIZE}）",
    )
    parser.add_argument(
        "--proofread-batch-size",
        type=positive_int,
        default=DEFAULT_PROOFREAD_BATCH_SIZE,
        help=f"LLM 校对每批处理的 transcript 窗口数（默认: {DEFAULT_PROOFREAD_BATCH_SIZE}）",
    )
    parser.add_argument(
        "--proofread-min-ratio",
        type=positive_float,
        default=DEFAULT_PROOFREAD_MIN_RATIO,
        help=f"校对文本最小长度比例，过短会重试或回退原文（默认: {DEFAULT_PROOFREAD_MIN_RATIO}）",
    )
    parser.add_argument(
        "--llm-concurrency",
        type=positive_int,
        default=int_env("LLM_CONCURRENCY", DEFAULT_LLM_CONCURRENCY),
        help=f"LLM 批次最大并发数；遇到限流可设为 1（默认: {DEFAULT_LLM_CONCURRENCY}）",
    )
    parser.add_argument(
        "--report-style",
        choices=["timeline", "brief"],
        default="timeline",
        help="报告风格：timeline=逐窗口时间线报告，brief=旧版结构化摘要（默认: timeline）",
    )
    parser.add_argument("--save-transcript", action="store_true", help="保存带时间窗口的转写文本")
    parser.add_argument("--detailed", action="store_true", help="生成更长、更细的分析报告")
    parser.add_argument("--output-dir", default=".", help="输出目录（默认: 当前目录）")
    parser.add_argument("--title", help="报告标题/节目标题")
    parser.add_argument("--guest", help="嘉宾信息")
    parser.add_argument("--host", help="主播信息")
    parser.add_argument("--series", help="节目系列信息")
    parser.add_argument("--context-note", help="额外背景说明，会写入 prompt 但不强制输出为事实")
    parser.add_argument(
        "--terminology",
        action="append",
        help="提供术语、人名、公司名等正确写法；可重复传入，用于 LLM 校对",
    )
    parser.add_argument(
        "--terminology-file",
        help="术语/专有名词参考文件，UTF-8 文本；用于 LLM 校对",
    )
    parser.add_argument("--term-profile", choices=("auto", "ai", "software", "cost", "custom", "off"),
                        default="auto", help="术语预校词典，custom 只用自定义映射，off 禁用本地替换")
    parser.add_argument("--terms-only", action="store_true", help="只做离线术语预校并导出逐窗变更记录")
    parser.add_argument("--global-summary", choices=("auto", "local", "off"), default="auto",
                        help="全局总结：auto 使用当前路线，local 本地摘编，off 保留旧版布局")
    parser.add_argument("--global-summary-file", help="已按时间窗口标注来源的全局总结 JSON")
    parser.add_argument("--enrich-report", help="为已有 Markdown 时间线补充全局总结，另存新文件")
    parser.add_argument("--interview", action="store_true", help="深度访谈精编，导出编辑任务，搭配 --interview-edits 时校验并发布")
    parser.add_argument("--interview-edits", help="当前 Agent 完成的访谈编辑稿路径")
    parser.add_argument("--interview-visual-manifest", help="同一节目的图文清单或 visual_manifest 断点，与编辑稿、逐窗报告合成四视图 HTML")
    parser.add_argument("--interview-reference", help="可选的独立同窗对照稿，例如已对齐的官方字幕")
    parser.add_argument("--interview-report", help="可选的逐窗口报告，校验后提供章节线索")
    parser.add_argument("--interview-translate", action="store_true", help="将访谈标为中文译编，原文仍保留原语言")
    return parser.parse_args()


def resolve_input_audio(args, temp_dir):
    input_path = args.input
    if is_url(input_path):
        bilibili_cookie = resolve_bilibili_cookie(args) if is_bilibili_url(input_path) else None
        if is_bilibili_url(input_path):
            audio_path = download_bilibili_audio(
                input_path,
                temp_dir,
                bbdown_path=args.bbdown_path,
                cookie=bilibili_cookie,
                timeout=args.bbdown_timeout,
                auto_install=args.bbdown_auto_install,
            )
            print(f"BBDown 下载完成: {audio_path.name}")
        else:
            if not check_yt_dlp():
                print("错误: 从 URL 下载需要 yt-dlp。请安装: pip install yt-dlp")
                sys.exit(1)
            print(f"下载音频: {input_path}")
            audio_path = download_audio(
                input_path,
                temp_dir,
                cookie=bilibili_cookie,
                cookies_file=args.ytdlp_cookies,
                cookies_from_browser=args.ytdlp_cookies_from_browser,
            )
            print(f"下载完成: {audio_path.name}")
    else:
        audio_path = Path(input_path)
        if not audio_path.exists():
            print(f"错误: 文件不存在: {audio_path}")
            sys.exit(1)

    if audio_path.suffix.lower() in VIDEO_EXTENSIONS:
        print("从视频提取音轨...")
        audio_mp3 = temp_dir / "audio.mp3"
        extract_audio_from_video(audio_path, audio_mp3)
        audio_path = audio_mp3
        print("音轨提取完成")

    return audio_path


def output_base_name(args):
    if args.title:
        return safe_stem(args.title, "podcast")
    if args.transcript_input:
        return safe_stem(strip_known_suffixes(Path(args.transcript_input).stem), "podcast")
    if args.input and is_bilibili_url(args.input):
        return safe_stem(extract_bilibili_bvid(args.input) or "bilibili", "bilibili")
    if args.input and is_url(args.input):
        return "podcast"
    return safe_stem(Path(args.input).stem, "podcast")


def load_transcript_from_file(path):
    transcript_path = Path(path)
    if not transcript_path.exists():
        print(f"错误: transcript 文件不存在: {transcript_path}")
        sys.exit(1)
    transcript = transcript_path.read_text(encoding="utf-8")
    if not parse_transcript_blocks(transcript):
        print("错误: transcript 文件不包含 `[HH:MM-HH:MM]` 时间窗口。")
        sys.exit(1)
    print(f"读取已有 transcript: {transcript_path} ({count_transcript_windows(transcript)} 个窗口)")
    return transcript


def attempt_api_visual_brief(*, llm_provider, transcript_blocks, report, report_path,
                             metadata, media_source, output_destination, batch_size,
                             concurrency, frame_provider=None, cache=DISABLED):
    try:
        result = generate_api_visual_brief(
            cache=cache,
            provider=llm_provider,
            calibrated_transcript_blocks=transcript_blocks,
            validated_timeline_report=report,
            trusted_metadata=metadata,
            media_source=media_source,
            output_destination=output_destination,
            complete=lambda messages, max_tokens, label: complete_with_retry(
                llm_provider,
                messages,
                max_tokens,
                label,
            ),
            parallel_map=ordered_parallel_map,
            batch_size=batch_size,
            concurrency=concurrency,
            frame_provider=frame_provider,
        )
        print(f"HTML visual brief saved: {result.html_path}")
        return result
    except VisualStageError as exc:
        print(f"Warning: visual stage failed: {exc}. Retained Markdown: {report_path}")
        return None


def visual_media_source(args):
    source_value = (
        getattr(args, "visual_video_input", None)
        or getattr(args, "visual_source_url", None)
        or args.input
    )
    if args.transcript_input and not (
        getattr(args, "visual_video_input", None) or getattr(args, "visual_source_url", None)
    ):
        return {"kind": "transcript", "url": None}
    source_url = source_value if source_value and is_url(source_value) else None
    if source_url:
        if Path(urlparse(source_url).path).suffix.lower() in AUDIO_EXTENSIONS:
            return {"kind": "audio", "url": source_url}
        return {"kind": "remote-video", "url": source_url}
    if source_value and Path(source_value).suffix.lower() in VIDEO_EXTENSIONS:
        return {"kind": "local-video", "url": None}
    return {"kind": "audio", "url": None}


def create_frame_provider(args, temp_dir, media_source):
    source_value = (
        getattr(args, "visual_video_input", None)
        or getattr(args, "visual_source_url", None)
        or args.input
    )
    if media_source["kind"] == "local-video":
        return lambda blocks, manifest, duration: extract_representative_frames(
            video_path=Path(source_value),
            calibrated_transcript_blocks=blocks,
            manifest=manifest,
            working_dir=temp_dir / "visual_frames",
            duration_seconds=duration,
        )
    if media_source["kind"] != "remote-video":
        return None

    def remote_frame_provider(blocks, manifest, duration):
        visual_dir = temp_dir / "remote_visual_media"
        try:
            if is_bilibili_url(source_value):
                video_path = download_bilibili_video(
                    source_value,
                    visual_dir,
                    bbdown_path=args.bbdown_path,
                    cookie=resolve_bilibili_cookie(args),
                    timeout=args.bbdown_timeout,
                    auto_install=args.bbdown_auto_install,
                )
            else:
                video_path = download_remote_video(
                    source_value,
                    visual_dir,
                    cookies_file=args.ytdlp_cookies,
                    cookies_from_browser=args.ytdlp_cookies_from_browser,
                )
            return extract_representative_frames(
                video_path=video_path,
                calibrated_transcript_blocks=blocks,
                manifest=manifest,
                working_dir=temp_dir / "visual_frames",
                duration_seconds=duration,
            )
        except Exception as exc:
            print(f"Warning: visual media download failed: {exc}")
            return []

    return remote_frame_provider


def load_validated_timeline_report(path, transcript):
    report_path = Path(path)
    if not report_path.is_file():
        raise VisualStageError(f"visual workflow report is missing: {report_path}")
    report = report_path.read_text(encoding="utf-8")
    validation = validate_timeline_report(transcript, report)
    if (
        validation["missing"]
        or validation["extra"]
        or validation["duplicates"]
        or not validation["has_core_table"]
        or not validation["core_table_valid"]
    ):
        errors = validation["core_table"]["errors"] + validation["missing"] + validation["extra"] + validation["duplicates"]
        raise VisualStageError("visual workflow report is not validated: " + "；".join(errors))
    return report


def _check_manual_edits(original, transcript, metadata):
    before, after = map(parse_transcript_blocks, (original, transcript))
    review = metadata["_quality_issues"]
    windows = [block["window"] for block in before]
    if len(set(windows)) != len(windows) or windows != [block["window"] for block in after]:
        review.append({"stage": "proofread", "reason": "原稿与校对稿窗口缺失、重复或乱序", "action": "停止发布"})
        raise ValueError("事实检查失败，请核对原稿与校对稿的时间窗口。")
    protected = []
    baseline, _ = _review_terms_cached(before, metadata, protected)
    review.extend(protected)
    for block, edited in zip(baseline, after):
        reasons = _edit_risks(block, edited["text"], protected)
        if not proofread_candidate_ok(block["text"], edited["text"], 0.65):
            reasons.append("校对稿为空、格式异常或过短")
        if reasons:
            review.append({"stage": "proofread", "window": block["window"], "action": "停止发布",
                           "reason": "、".join(reasons)})
    if any(item["action"] == "停止发布" for item in review):
        raise ValueError("校对稿事实检查失败，请按质量检查报告复核对应窗口。")


def _write_quality(path, quality):
    issues = quality["issues"]
    issues.sort(key=lambda item: (item.get("window", ""), item["stage"]))
    status = quality.get("status", "review" if issues else "passed")
    payload = dict(quality, status=status, issue_count=len(issues),
                   review_windows=sorted({i["window"] for i in issues if i.get("window")}))
    _atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2))
    print(f"质量检查 {status}，{len(issues)} 项需关注，详见 {path}")


def main():
    args = parse_args()

    if args.interview_visual_manifest and not (args.interview and args.interview_report and args.interview_edits):
        sys.exit("--interview-visual-manifest 需要 --interview、--interview-report 和 --interview-edits")
    if args.interview or args.interview_edits or args.interview_reference or args.interview_report or args.interview_translate:
        if (not args.interview or not args.transcript_input or args.input or args.self_test
                or args.forget_asr_credentials or args.transcribe_only or args.proofread_only
                or args.terms_only or args.enrich_report or args.export_ide_prompts or args.manual_sections_dir
                or args.export_visual_prompts or args.prepare_visual_synthesis or args.manual_visual_dir
                or args.report_style != "timeline"):
            sys.exit("请单独使用 --interview --transcript-input 校对稿，使用当前 Agent 编辑，不调用 API。")
        try:
            transcript = load_transcript_from_file(args.transcript_input)
            blocks = parse_transcript_blocks(transcript)
            if args.original_transcript:
                _check_manual_edits(load_transcript_from_file(args.original_transcript), transcript,
                                    dict(build_metadata(args, output_base_name(args), None), _quality_issues=[]))
            hints = {}
            if args.interview_report:
                report = load_validated_timeline_report(args.interview_report, transcript)
                hints = {row[0]: row[1] for row in core_table_rows(report)[0]}
            reference = None
            if args.interview_reference:
                reference = parse_transcript_blocks(load_transcript_from_file(args.interview_reference))
            base, out = output_base_name(args), Path(args.output_dir)
            edition = interview.prepare(args, base, blocks, window_has_usable_speech, hints, reference)
            if edition is None:
                return
            if args.interview_visual_manifest:
                path = Path(args.interview_visual_manifest)
                out.mkdir(parents=True, exist_ok=True)
                media = visual_media_source(args)
                with tempfile.TemporaryDirectory() as temp:
                    # A source link alone must not trigger a download during offline replay.
                    frames = create_frame_provider(args, Path(temp), media) if args.visual_video_input else None
                    result = render_manual_visual_brief(
                        calibrated_transcript_blocks=blocks, validated_timeline_report=report,
                        trusted_metadata={"title": edition["title"]}, media_source=media,
                        prompt_root=path.parent, manifest_path=path, frame_provider=frames,
                        output_destination=out / f"{base}_图文速览.html", edition=edition,
                    )
                print(result.html_path)
            interview.publish(edition, blocks, reference, out, base)
        except (OSError, ValueError, VisualStageError) as exc:
            sys.exit(f"访谈精编未发布或交付不完整，{exc}")
        return

    if args.self_test:
        run_self_test()
        return

    if args.forget_asr_credentials:
        removed = forget_asr_credentials(args.asr_provider)
        print(
            f"已删除 {args.asr_provider} ASR 的本机凭据缓存。"
            if removed
            else f"{args.asr_provider} ASR 没有本机凭据缓存。"
        )
        return

    if not args.input and not args.transcript_input:
        print("错误: 缺少输入音频/视频文件路径、URL，或 --transcript-input。")
        sys.exit(2)
    if args.original_transcript and (not args.transcript_input or args.input or args.transcribe_only or args.terms_only):
        sys.exit("--original-transcript 需搭配 --transcript-input 校对稿。")

    visual_actions = sum(
        bool(value)
        for value in (
            args.export_visual_prompts,
            args.prepare_visual_synthesis,
            args.manual_visual_dir,
        )
    )
    if visual_actions > 1:
        print("Error: choose only one manual visual workflow action.")
        sys.exit(2)
    if args.terms_only or args.enrich_report:
        if (not args.transcript_input or args.input or (args.terms_only and args.enrich_report)
                or visual_actions or args.transcribe_only or args.proofread_only
                or args.export_ide_prompts or args.manual_sections_dir):
            sys.exit("术语预校与已有报告增强请单独使用 --transcript-input。")
    if args.global_summary_file and args.global_summary != "auto":
        sys.exit("--global-summary-file 仅适用于 --global-summary auto。")
    if args.enrich_report and args.global_summary == "off":
        sys.exit("--enrich-report 需要开启全局总结。")
    if args.terms_only and args.term_profile == "off":
        sys.exit("--terms-only 需要开启术语词典。")
    if args.global_summary_file and not Path(args.global_summary_file).is_file():
        sys.exit("找不到全局总结 JSON。")
    if not visual_actions and not args.transcribe_only and not args.enrich_report:
        review_terms([], resolve_terminology(args), args.term_profile)
    if visual_actions and (not args.transcript_input or not args.visual_report_input):
        print("Error: manual visual workflows require --transcript-input and --visual-report-input.")
        sys.exit(2)
    if args.prepare_visual_synthesis and not args.visual_prompts_dir:
        print("Error: --prepare-visual-synthesis requires --visual-prompts-dir.")
        sys.exit(2)

    if (args.export_ide_prompts or args.manual_sections_dir) and args.report_style != "timeline":
        print("错误: IDE/manual 工作流只支持 --report-style timeline。")
        sys.exit(2)
    if args.transcribe_only and args.proofread_only:
        print("错误: --transcribe-only 和 --proofread-only 不能同时使用。")
        sys.exit(2)
    if args.no_proofread and args.proofread_mode not in (None, "skip"):
        print("错误: --no-proofread 只能与 --proofread-mode skip 同时使用。")
        sys.exit(2)
    if args.proofread_only and (args.no_proofread or args.proofread_mode in ("inline", "skip")):
        print("错误: --proofread-only 需要 separate 校对模式。")
        sys.exit(2)
    if args.proofread_only and (args.export_ide_prompts or args.manual_sections_dir):
        print("错误: --proofread-only 不能与 --export-ide-prompts 或 --manual-sections-dir 同时使用。")
        sys.exit(2)
    if args.proofread_mode == "inline" and args.report_style != "timeline":
        print("错误: --proofread-mode inline 只支持 --report-style timeline。")
        sys.exit(2)

    proofread_mode = select_proofread_mode(
        "separate" if args.proofread_only else args.proofread_mode,
        args.no_proofread,
        args.transcript_input,
    )

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    temp_dir = Path(tempfile.mkdtemp(prefix="mimo_asr_"))
    quality = None
    cache = DISABLED

    try:
        start_time = time.time()
        base_name = output_base_name(args)
        if not args.no_resume:
            cache = PipelineCache(output_dir / f"{base_name}_checkpoints")
        duration_seconds = None
        transcript_path = Path(args.transcript_input) if args.transcript_input else None
        asr_checkpoint_path = None

        if args.transcript_input:
            transcript = load_transcript_from_file(args.transcript_input)
        else:
            if not check_ffmpeg():
                print("错误: 未找到 ffmpeg 或 ffprobe。请配置 PATH 或将 FFMPEG_EXE 指向完整安装中的 ffmpeg 可执行文件。")
                sys.exit(1)

            asr_provider = create_asr_provider(args)
            audio_path = resolve_input_audio(args, temp_dir)
            duration_seconds = get_audio_duration(audio_path)
            if not args.no_resume:
                asr_checkpoint_path = output_dir / f"{base_name}_asr_checkpoint.json"
            print("\n=== ASR 转写 ===")
            try:
                transcript = transcribe_audio(
                    asr_provider,
                    audio_path,
                    temp_dir,
                    segment_minutes=args.segment_minutes,
                    duration_seconds=duration_seconds,
                    checkpoint_path=asr_checkpoint_path,
                    checkpoint_id=str(args.input),
                    cache=cache,
                )
            except Exception as exc:
                if handle_asr_authentication_error(asr_provider, exc):
                    sys.exit(1)
                raise
            transcript_path = output_dir / f"{base_name}_转写.txt"
            _atomic_write_text(transcript_path, transcript)
            if asr_checkpoint_path and asr_checkpoint_path.exists():
                asr_checkpoint_path.unlink()
            print(f"转写文本已保存: {transcript_path}")

        metadata = build_metadata(args, base_name, duration_seconds)
        metadata["_cache"] = cache
        input_is_calibrated = bool(
            args.transcript_input
            and Path(args.transcript_input).stem.endswith(("_校对", "_calibrated"))
        )
        metadata["transcript_stage"] = "calibrated" if input_is_calibrated else "raw_asr"

        if not args.transcribe_only and (not visual_actions or args.original_transcript):
            suffix = "复验质量检查" if visual_actions else "质量检查"
            quality_path = output_dir / f"{base_name}_{suffix}.json"
            for source in (transcript_path, args.original_transcript, args.global_summary_file,
                           args.enrich_report, args.terminology_file, args.visual_report_input):
                if source and Path(source).resolve() == quality_path.resolve():
                    raise ValueError("质量检查文件与输入同名，请另选输出目录。")
            quality = {"windows": count_transcript_windows(transcript), "issues": [],
                       "proofreading": "not_compared", "summary": "not_checked"}
            metadata["_quality_issues"] = quality["issues"]
            if args.original_transcript:
                quality["proofreading"] = "manual_comparison"
                _check_manual_edits(load_transcript_from_file(args.original_transcript), transcript, metadata)
                metadata["transcript_stage"] = "calibrated"

        if args.enrich_report:
            old_report = load_validated_timeline_report(args.enrich_report, transcript)
            blocks = parse_transcript_blocks(transcript)
            rows, _ = core_table_rows(old_report)
            metadata["_summary_dir"] = output_dir / f"{base_name}_summary_levels"
            report = global_summary.enrich(old_report, blocks, rows, metadata)
            quality["summary"] = "local" if "> 本地摘编" in report else "validated"
            target = output_dir / f"{base_name}_含全局总结.md"
            if target.resolve() == Path(args.enrich_report).resolve():
                sys.exit("请另选输出目录或标题，避免覆盖原报告。")
            _atomic_write_text(target, report)
            print(f"已保留原报告，增强版保存至 {target}")
            return

        if args.terms_only or (proofread_mode == "separate" and not (
            args.transcribe_only or visual_actions or args.export_ide_prompts or args.manual_sections_dir
        )):
            before = parse_transcript_blocks(transcript)
            if not before or len({b["window"] for b in before}) != len(before):
                raise ValueError("术语预校需要有效且不重复的时间窗口。")
            reviewed, audit = _review_terms_cached(before, metadata, quality["issues"] if args.terms_only else [])
            quality["proofreading"] = "terms_only" if args.terms_only else "automatic_comparison"
            if args.terms_only:
                target = output_dir / f"{base_name}_术语预校.txt"
                if target.resolve() == transcript_path.resolve():
                    sys.exit("请另选输出目录或标题，避免覆盖输入稿。")
                _atomic_write_text(target, blocks_to_transcript(reviewed))
                print(f"术语预校稿已保存至 {target}")
            trace = output_dir / f"{base_name}_术语修正.json"
            if audit or args.terms_only or trace.is_file():
                if transcript_path and trace.resolve() == transcript_path.resolve():
                    sys.exit("术语修正记录与输入文件同名，请另选输出目录。")
                _atomic_write_text(trace, json.dumps(audit, ensure_ascii=False, indent=2))
                print(f"术语修正记录已保存至 {trace}")
            if args.terms_only:
                return

        if visual_actions:
            metadata.pop("global_summary_file", None)
            metadata.pop("_quality_issues", None)
            metadata.pop("_cache", None)
            blocks = parse_transcript_blocks(transcript)
            report = load_validated_timeline_report(args.visual_report_input, transcript)
            if quality is not None and "## 全局深度总结" in report:
                quality["summary"] = "validated"
            if args.export_visual_prompts:
                prompt_root = export_visual_prompts(
                    calibrated_transcript_blocks=blocks,
                    validated_timeline_report=report,
                    trusted_metadata=metadata,
                    output_dir=output_dir,
                    base_name=base_name,
                    batch_size=args.timeline_batch_size,
                )
                print(f"Visual prompts exported: {prompt_root}")
            elif args.prepare_visual_synthesis:
                synthesis_path = prepare_visual_synthesis(
                    calibrated_transcript_blocks=blocks,
                    validated_timeline_report=report,
                    trusted_metadata=metadata,
                    media_source=visual_media_source(args),
                    prompt_root=args.visual_prompts_dir,
                    batch_size=args.timeline_batch_size,
                )
                print(f"Visual synthesis prompt prepared: {synthesis_path}")
            else:
                media_source = visual_media_source(args)
                result = render_manual_visual_brief(
                    calibrated_transcript_blocks=blocks,
                    validated_timeline_report=report,
                    trusted_metadata=metadata,
                    media_source=media_source,
                    prompt_root=args.manual_visual_dir,
                    output_destination=output_dir / f"{base_name}_图文速览.html",
                    frame_provider=create_frame_provider(args, temp_dir, media_source),
                )
                print(f"HTML visual brief saved: {result.html_path}")
            return

        if args.transcribe_only:
            print("\n=== 完成 ===")
            print("已按时间窗口完成转写，跳过 LLM 总结。")
            if transcript_path:
                print(f"转写文本: {transcript_path}")
            print(f"窗口数: {count_transcript_windows(transcript)}")
            return

        if input_is_calibrated and args.proofread_mode is None and not args.no_proofread:
            print("检测到已校对 transcript，自动跳过重复校对；可用 --proofread-mode separate 强制重跑。")

        if args.proofread_only:
            if transcript_path is None:
                transcript_path = output_dir / f"{base_name}_转写.txt"
                transcript_path.write_text(transcript, encoding="utf-8")
                print(f"原始转写文本已保存: {transcript_path}")

            print("\n=== LLM 校对 ===")
            llm_provider = create_llm_provider(args)
            transcript = proofread_transcript(
                llm_provider,
                transcript,
                metadata,
                batch_size=args.proofread_batch_size,
                min_ratio=args.proofread_min_ratio,
                concurrency=args.llm_concurrency,
            )
            metadata["transcript_stage"] = "calibrated"
            calibrated_path = output_dir / f"{base_name}_校对.txt"
            _atomic_write_text(calibrated_path, transcript)
            transcript_path = calibrated_path
            print(f"校对文本已保存: {calibrated_path}")
            print("\n=== 完成 ===")
            print("已完成 LLM 校对，跳过总结报告。")
            print(f"校对文本: {transcript_path}")
            print(f"窗口数: {count_transcript_windows(transcript)}")
            return

        if args.export_ide_prompts:
            print("\n=== 导出 IDE prompts ===")
            prompt_root = export_ide_prompts(
                transcript,
                metadata,
                output_dir,
                base_name,
                batch_size=args.timeline_batch_size,
                detailed=args.detailed,
                prompt_dir=args.ide_prompts_dir,
                transcript_path=transcript_path,
            )
            print(f"IDE prompts 已导出: {prompt_root}")
            print(f"请把 prompts/ 中每批 prompt 的模型输出保存到: {prompt_root / 'sections'}")
            print("保存完成后用 --manual-sections-dir 合并生成最终报告。")
            return

        visual_llm_provider = None
        if args.manual_sections_dir:
            print("\n=== 合并 IDE 手动章节 ===")
            report = generate_manual_report(transcript, metadata, args.manual_sections_dir)
        else:
            print("\n=== LLM 总结 ===")
            llm_provider = create_llm_provider(args)
            visual_llm_provider = llm_provider
            if args.report_style == "timeline":
                if proofread_mode == "separate" and transcript_path is None:
                    transcript_path = output_dir / f"{base_name}_转写.txt"
                    transcript_path.write_text(transcript, encoding="utf-8")
                    print(f"原始转写文本已保存: {transcript_path}")

                calibrated, report = generate_timeline_outputs(
                    llm_provider,
                    transcript,
                    metadata,
                    proofread_mode=proofread_mode,
                    proofread_batch_size=args.proofread_batch_size,
                    proofread_min_ratio=args.proofread_min_ratio,
                    timeline_batch_size=args.timeline_batch_size,
                    detailed=args.detailed,
                    concurrency=args.llm_concurrency,
                )
                if calibrated is not None:
                    transcript = calibrated
                    metadata["transcript_stage"] = "calibrated"
                    calibrated_path = output_dir / f"{base_name}_校对.txt"
                    _atomic_write_text(calibrated_path, transcript)
                    transcript_path = calibrated_path
                    print(f"校对文本已保存: {calibrated_path}")
            else:
                if proofread_mode == "separate":
                    if transcript_path is None:
                        transcript_path = output_dir / f"{base_name}_转写.txt"
                        transcript_path.write_text(transcript, encoding="utf-8")
                        print(f"原始转写文本已保存: {transcript_path}")
                    transcript = proofread_transcript(
                        llm_provider,
                        transcript,
                        metadata,
                        batch_size=args.proofread_batch_size,
                        min_ratio=args.proofread_min_ratio,
                        concurrency=args.llm_concurrency,
                    )
                    metadata["transcript_stage"] = "calibrated"
                    calibrated_path = output_dir / f"{base_name}_校对.txt"
                    _atomic_write_text(calibrated_path, transcript)
                    transcript_path = calibrated_path
                    print(f"校对文本已保存: {calibrated_path}")
                report = generate_report(
                    llm_provider,
                    transcript,
                    metadata,
                    report_style=args.report_style,
                    detailed=args.detailed,
                    batch_size=args.timeline_batch_size,
                    concurrency=args.llm_concurrency,
                )

        report_suffix = "逐窗口深度解读" if args.report_style == "timeline" else "报告"
        if args.detailed and args.report_style != "timeline":
            report_suffix = "深度报告"
        report_path = output_dir / f"{base_name}_{report_suffix}.md"
        if args.report_style == "timeline" and "## 全局深度总结" in report:
            quality["summary"] = "local" if "> 本地摘编" in report else "validated"
        summary_pending = metadata.pop("_summary_pending", False)
        _atomic_write_text(report_path, report)
        metadata.pop("global_summary_file", None)
        metadata.pop("_quality_issues", None)
        metadata.pop("_cache", None)
        quality["checkpoints"] = cache.stats()
        _write_quality(quality_path, quality)
        quality = None
        print(f"报告已保存: {report_path}")
        if summary_pending:
            print("=== 中间状态：分层总结待完成，暂不导出视觉任务 ===")
            return
        pipeline_complete = True
        if args.report_style == "timeline" and visual_llm_provider is not None:
            media_source = visual_media_source(args)
            frame_provider = create_frame_provider(args, temp_dir, media_source)
            visual_result = attempt_api_visual_brief(
                cache=cache,
                llm_provider=visual_llm_provider,
                transcript_blocks=parse_transcript_blocks(transcript),
                report=report,
                report_path=report_path,
                metadata=metadata,
                media_source=media_source,
                output_destination=output_dir / f"{base_name}_图文速览.html",
                batch_size=args.timeline_batch_size,
                concurrency=args.llm_concurrency,
                frame_provider=frame_provider,
            )
            if visual_result is None:
                pipeline_complete = False
        elif args.report_style == "timeline" and args.manual_sections_dir:
            try:
                prompt_root = export_visual_prompts(
                    calibrated_transcript_blocks=parse_transcript_blocks(transcript),
                    validated_timeline_report=report,
                    trusted_metadata=metadata,
                    output_dir=output_dir,
                    base_name=base_name,
                    batch_size=args.timeline_batch_size,
                )
                print(f"Visual prompts exported: {prompt_root}")
                print("Save JSON-only batch results, then run prepare and manual render stages.")
                pipeline_complete = False
            except Exception as exc:
                print(
                    f"Warning: visual prompt stage failed: {exc}. "
                    f"Retained Markdown: {report_path}"
                )
                pipeline_complete = False
        elapsed = time.time() - start_time
        print("\n=== 完成 ===" if pipeline_complete else "\n=== 中间状态：HTML 待生成 ===")
        print(f"总耗时: {elapsed:.1f} 秒")
        print(f"转写文本: {len(transcript)} 字符")
        print(f"报告: {len(report)} 字符")
        if not pipeline_complete:
            print("TXT 与 Markdown 已保留；生成并校验 HTML 后才能完成默认三产物任务。")

    except (Exception, SystemExit) as exc:
        if quality is not None:
            quality["status"] = "blocked"
            # Never copy raw exception strings, input text or credentials to the audit file.
            if not any(i["action"] == "停止发布" for i in quality["issues"]):
                refs = sorted(set(re.findall(r"\d{2}:\d{2}-\d{2}:\d{2}", str(exc))))
                reason = type(exc).__name__
                if "与所引窗口" in str(exc) or "全局总结" in str(exc):
                    reason = "全局总结与来源或格式不符"
                elif "校验失败" in str(exc) or isinstance(exc, VisualStageError):
                    reason = "章节、观点或依据校验失败"
                for window in refs or [""]:
                    quality["issues"].append({"stage": "pipeline", "window": window,
                                              "reason": reason, "action": "停止发布"})
        raise
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
        if quality is not None:
            quality["checkpoints"] = cache.stats()
            _write_quality(quality_path, quality)
        if cache.root and (cache.hits or cache.writes):
            print(f"断点 {cache.root}，复用 {dict(cache.hits)}，保存 {dict(cache.writes)}")


if __name__ == "__main__":
    main()
