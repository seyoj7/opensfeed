import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen
from config import IMAGE_DIR, VIDEO_DIR


def _filename(platform, post_id, index):
    if platform not in ("instagram", "x") or not re.fullmatch(
        r"[A-Za-z0-9_-]+", post_id
    ):
        raise ValueError("Invalid platform or post ID for media filename")
    return f"{platform}_{post_id}_{index}"


def _exists(path):
    return path.is_file() and path.stat().st_size > 0


def download_videos(urls, platform, post_id, existing_paths=()):
    if not urls:
        return []

    VIDEO_DIR.mkdir(parents=True, exist_ok=True)
    paths = []
    created_paths = []
    try:
        for index, url in enumerate(urls, 1):
            name = _filename(platform, post_id, index)
            parsed = urlsplit(url)
            if parsed.scheme != "https" or not parsed.hostname:
                raise ValueError(f"Video {index} does not have a valid HTTPS URL")
            if not parsed.path.lower().endswith((".mp4", ".m3u8")):
                raise ValueError(f"Video {index} is not an MP4 or M3U8 URL")
            existing = (
                Path(existing_paths[index - 1])
                if index <= len(existing_paths) and existing_paths[index - 1]
                else None
            )
            if existing and _exists(existing):
                paths.append(existing)
                continue
            path = VIDEO_DIR / f"{name}.mp4"
            if _exists(path):
                paths.append(path)
                continue
            temporary = path.with_suffix(".part.mp4")
            try:
                temporary.unlink(missing_ok=True)
                if parsed.path.lower().endswith(".m3u8"):
                    ffmpeg = Path(__file__).resolve().parent.parent / "bin" / "ffmpeg.exe"
                    if not ffmpeg.is_file():
                        ffmpeg = shutil.which("ffmpeg")
                    if not ffmpeg:
                        raise RuntimeError("Place ffmpeg.exe in the project's bin folder or add FFmpeg to PATH")
                    subprocess.run(
                        [str(ffmpeg), "-nostdin", "-loglevel", "error", "-i", url,
                         "-c", "copy", str(temporary)],
                        check=True,
                        capture_output=True,
                        text=True,
                    )
                else:
                    with urlopen(url, timeout=30) as source, temporary.open("xb") as target:
                        shutil.copyfileobj(source, target)
                temporary.replace(path)
            except (OSError, subprocess.CalledProcessError) as exc:
                temporary.unlink(missing_ok=True)
                raise RuntimeError(f"Could not download video {index}: {exc}") from exc
            paths.append(path)
            created_paths.append(path)
    except Exception:
        for path in created_paths:
            path.unlink(missing_ok=True)
        raise
    return [str(path) for path in paths]


def download_images(urls, platform, post_id, existing_paths=()):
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
    paths = []
    created_paths = []
    try:
        for index, url in enumerate(urls, 1):
            name = _filename(platform, post_id, index)
            parsed = urlsplit(url)
            if parsed.scheme != "https" or not parsed.hostname:
                raise ValueError(f"Image {index} does not have a valid HTTPS URL")
            existing = (
                Path(existing_paths[index - 1])
                if index <= len(existing_paths) and existing_paths[index - 1]
                else None
            )
            if existing and _exists(existing):
                paths.append(existing)
                continue
            saved = next(
                (IMAGE_DIR / f"{name}{ext}" for ext in extensions.values()
                 if _exists(IMAGE_DIR / f"{name}{ext}")),
                None,
            )
            if saved:
                paths.append(saved)
                continue
            try:
                with urlopen(url, timeout=30) as source:
                    content_type = source.headers.get("Content-Type", "").split(";")[0].lower()
                    extension = extensions.get(content_type)
                    if not extension:
                        raise ValueError(f"Image {index} has an unsupported content type: {content_type or 'missing'}")
                    path = IMAGE_DIR / f"{name}{extension}"
                    temporary = path.with_suffix(f".part{extension}")
                    try:
                        temporary.unlink(missing_ok=True)
                        with temporary.open("xb") as target:
                            shutil.copyfileobj(source, target)
                        temporary.replace(path)
                    except OSError:
                        temporary.unlink(missing_ok=True)
                        raise
            except OSError as exc:
                raise RuntimeError(f"Could not download image {index}: {exc}") from exc
            paths.append(path)
            created_paths.append(path)
    except Exception:
        for path in created_paths:
            path.unlink(missing_ok=True)
        raise
    return [str(path) for path in paths]
