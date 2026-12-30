import logging
import math
import re
import shutil
import subprocess
import sys
from collections.abc import Generator, Iterable, Sequence
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import SplitResult, urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4

from config import (
    BASE_DIR,
    IMAGE_DIR,
    MAX_VIDEO_DURATION_SECONDS,
    VIDEO_DIR,
    VIDEO_DOWNLOAD_TIMEOUT_SECONDS,
)
from platforms.config import PLATFORMS

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) "
    "Gecko/20100101 Firefox/133.0"
)


def _filename(platform: str, post_id: str, index: int) -> str:
    if platform not in PLATFORMS or not re.fullmatch(
        r"[A-Za-z0-9_-]+", post_id
    ):
        raise ValueError("Invalid platform or post ID for media filename")
    return f"{platform}_{post_id}_{index}"


def _exists(path: Path) -> bool:
    return path.is_file() and path.stat().st_size > 0


def _validate_url(url: str, index: int, kind: str) -> SplitResult:
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError(f"{kind} {index} does not have a valid HTTPS URL")
    if kind == "Video" and not parsed.path.lower().endswith((".mp4", ".m3u8")):
        raise ValueError(f"Video {index} is not an MP4 or M3U8 URL")
    return parsed


def _existing_file(
    existing_paths: Sequence[str | None],
    index: int,
    candidates: Iterable[Path],
) -> Path | None:
    if index <= len(existing_paths):
        existing_path = existing_paths[index - 1]
        if existing_path:
            saved = Path(existing_path)
            if _exists(saved):
                return saved
    return next((path for path in candidates if _exists(path)), None)


@contextmanager
def _temporary_file(path: Path) -> Generator[Path]:
    temporary = path.with_name(f"{path.stem}.{uuid4().hex}.part{path.suffix}")
    try:
        yield temporary
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _find_binary(name: str) -> Path | str:
    if sys.platform == "win32":
        candidate = BASE_DIR / "bin" / f"{name}.exe"
        if candidate.is_file():
            return candidate
    found = shutil.which(name)
    if found:
        return found
    if sys.platform == "win32":
        raise RuntimeError(
            f"Place {name}.exe in the project's bin folder or add {name} to PATH"
        )
    raise RuntimeError(f"Add {name} to PATH")


def ffmpeg() -> Path | str:
    return _find_binary("ffmpeg")


def ffprobe() -> Path | str:
    return _find_binary("ffprobe")


def video_duration(source: Path | str) -> float:
    command = [str(ffprobe()), "-v", "error"]
    if not Path(source).is_file():
        command.extend(["-protocol_whitelist", "https,tls,tcp,crypto"])
    command.extend(
        [
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(source),
        ]
    )
    result = subprocess.run(
        command,
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    duration = float(result.stdout.strip())
    if not math.isfinite(duration) or duration < 0:
        raise ValueError("Invalid video duration")
    return duration


def download_videos(
    urls: Sequence[str | None],
    platform: str,
    post_id: str,
    existing_paths: Sequence[str | None] = (),
) -> list[str | None]:
    if not urls:
        return []

    VIDEO_DIR.mkdir(parents=True, exist_ok=True)
    paths: list[Path | None] = []
    created_paths: list[Path] = []
    try:
        for index, url in enumerate(urls, 1):
            if url is None:
                paths.append(None)
                continue
            name = _filename(platform, post_id, index)
            parsed = _validate_url(url, index, "Video")
            path = VIDEO_DIR / f"{name}.mp4"
            existing = _existing_file(existing_paths, index, (path,))
            try:
                duration = video_duration(existing or url)
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
                logging.warning(
                    "Skipping video %s: FFprobe could not determine its duration", index
                )
                paths.append(None)
                continue
            if duration > MAX_VIDEO_DURATION_SECONDS:
                raise ValueError(
                    f"Videos more than {MAX_VIDEO_DURATION_SECONDS // 60} minutes are not allowed"
                )
            if existing:
                paths.append(existing)
                continue
            try:
                with _temporary_file(path) as temporary:
                    if parsed.path.lower().endswith(".m3u8"):
                        subprocess.run(
                            [
                                str(ffmpeg()),
                                "-nostdin",
                                "-loglevel",
                                "error",
                                "-protocol_whitelist",
                                "https,tls,tcp,crypto",
                                "-i",
                                url,
                                "-c",
                                "copy",
                                str(temporary),
                            ],
                            check=True,
                            capture_output=True,
                            text=True,
                            timeout=VIDEO_DOWNLOAD_TIMEOUT_SECONDS,
                        )
                    else:
                        with urlopen(
                            Request(url, headers={"User-Agent": USER_AGENT}),
                            timeout=30,
                        ) as source, temporary.open("xb") as target:
                            shutil.copyfileobj(source, target)
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError(
                    f"Video {index} download timed out after {VIDEO_DOWNLOAD_TIMEOUT_SECONDS}s"
                ) from exc
            except (OSError, subprocess.CalledProcessError) as exc:
                raise RuntimeError(f"Could not download video {index}: {exc}") from exc
            paths.append(path)
            created_paths.append(path)
    except Exception:
        for path in created_paths:
            path.unlink(missing_ok=True)
        raise
    return [str(path) if path else None for path in paths]


def download_images(
    urls: Sequence[str],
    platform: str,
    post_id: str,
    existing_paths: Sequence[str | None] = (),
) -> list[str]:
    if not urls:
        return []

    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    extensions = {
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
        "image/gif": ".gif",
        "image/avif": ".avif",
    }
    paths: list[Path] = []
    created_paths: list[Path] = []
    try:
        for index, url in enumerate(urls, 1):
            name = _filename(platform, post_id, index)
            _validate_url(url, index, "Image")
            saved = _existing_file(
                existing_paths,
                index,
                (IMAGE_DIR / f"{name}{ext}" for ext in extensions.values()),
            )
            if saved:
                paths.append(saved)
                continue
            try:
                with urlopen(
                    Request(url, headers={"User-Agent": USER_AGENT}),
                    timeout=30,
                ) as source:
                    content_type = (
                        source.headers.get("Content-Type", "").split(";")[0].lower()
                    )
                    extension = extensions.get(content_type)
                    if not extension:
                        raise ValueError(
                            f"Image {index} has an unsupported content type: "
                            f"{content_type or 'missing'}"
                        )
                    path = IMAGE_DIR / f"{name}{extension}"
                    with _temporary_file(path) as temporary:
                        with temporary.open("xb") as target:
                            shutil.copyfileobj(source, target)
            except OSError as exc:
                raise RuntimeError(f"Could not download image {index}: {exc}") from exc
            paths.append(path)
            created_paths.append(path)
    except Exception:
        for path in created_paths:
            path.unlink(missing_ok=True)
        raise
    return [str(path) for path in paths]


def encode_images(image_paths: Sequence[str | Path]) -> list[bytes]:
    scale_filter = (
        "scale=w='if(gte(iw,ih),min(iw,768),-2)':"
        "h='if(gte(iw,ih),-2,min(ih,768))':out_range=pc,"
        "format=yuvj420p"
    )
    encoded: list[bytes] = []
    for index, image_path in enumerate(image_paths, 1):
        path = Path(image_path)
        try:
            if not path.is_file():
                raise FileNotFoundError(f"Image not found: {path}")
            result = subprocess.run(
                [
                    str(ffmpeg()),
                    "-nostdin",
                    "-loglevel",
                    "error",
                    "-i",
                    str(path),
                    "-frames:v",
                    "1",
                    "-vf",
                    scale_filter,
                    "-q:v",
                    "4",
                    "-c:v",
                    "mjpeg",
                    "-f",
                    "image2pipe",
                    "pipe:1",
                ],
                check=True,
                capture_output=True,
            )
            data = result.stdout
            if not data or not data.startswith(b"\xff\xd8"):
                raise RuntimeError(f"FFmpeg produced no valid JPEG for {path}")
            end = data.rfind(b"\xff\xd9")
            if end == -1:
                raise RuntimeError(f"Could not parse JPEG output for {path}")
            encoded.append(data[: end + 2])
        except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
            logging.warning("Skipping image %s (%s): %s", index, path, exc)
    return encoded
