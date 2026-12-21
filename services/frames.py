import subprocess
from pathlib import Path

from config import DEBUG_SAVE_FRAMES, FRAMES_DIR
from services.downloader import _ffmpeg


def extract_frames(video_path):
    video = Path(video_path)
    if not video.is_file():
        raise FileNotFoundError(f"Video not found: {video}")

    frame_dir = FRAMES_DIR / f"{video.stem}_frames"
    for old_frame in frame_dir.glob("frame_*.jpg"):
        old_frame.unlink()
    if DEBUG_SAVE_FRAMES:
        frame_dir.mkdir(parents=True, exist_ok=True)

    try:
        result = subprocess.run(
            [
                str(_ffmpeg()),
                "-nostdin",
                "-loglevel",
                "error",
                "-i",
                str(video),
                "-an",
                "-vf",
                "fps=1",
                "-c:v",
                "mjpeg",
                "-f",
                "image2pipe",
                "pipe:1",
            ],
            check=True,
            capture_output=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        detail = (
            (exc.stderr or b"").decode("utf-8", errors="replace").strip()
            if isinstance(exc, subprocess.CalledProcessError)
            else str(exc)
        )
        raise RuntimeError(f"Could not extract frames from {video}: {detail}") from exc

    data = result.stdout
    if not data:
        raise RuntimeError(
            f"Could not extract frames from {video}: FFmpeg produced no frames"
        )

    start = 0
    index = 1
    while start < len(data):
        if data[start : start + 2] != b"\xff\xd8":
            raise RuntimeError(f"Could not parse frames from {video}")
        end = data.find(b"\xff\xd9", start + 2)
        if end == -1:
            raise RuntimeError(f"Could not parse frames from {video}")
        frame = data[start : end + 2]
        if DEBUG_SAVE_FRAMES:
            (frame_dir / f"frame_{index:06d}.jpg").write_bytes(frame)
        yield frame
        start = end + 2
        index += 1
