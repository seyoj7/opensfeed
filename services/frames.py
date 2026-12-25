import subprocess
from pathlib import Path
from typing import TypedDict

from config import DEBUG_SAVE_FRAMES, FRAMES_DIR
from services.downloader import ffmpeg, video_duration

MAX_FRAME_DIMENSION = 768


class Frame(TypedDict):
    timestamp: float
    data: bytes


SCALE_FILTER = (
    f"scale=w='if(gte(iw,ih),min(iw,{MAX_FRAME_DIMENSION}),-2)':"
    f"h='if(gte(iw,ih),-2,min(ih,{MAX_FRAME_DIMENSION}))':out_range=pc,"
    "format=yuvj420p"
)


def frame_count_for_duration(duration: float) -> int:
    if duration < 15:
        return 3
    if duration <= 30:
        return 4
    if duration <= 60:
        return 5
    if duration <= 120:
        return 6
    return 8


def extract_frames(video_path: Path | str) -> list[Frame]:
    video = Path(video_path)
    if not video.is_file():
        raise FileNotFoundError(f"Video not found: {video}")

    frame_dir = FRAMES_DIR / f"{video.stem}_frames"
    for old_frame in frame_dir.glob("frame_*.jpg"):
        old_frame.unlink()
    if DEBUG_SAVE_FRAMES:
        frame_dir.mkdir(parents=True, exist_ok=True)

    duration = video_duration(video)
    count = frame_count_for_duration(duration)
    timestamps = [round(duration * i / count, 2) for i in range(count)]

    frames: list[Frame] = []
    for index, timestamp in enumerate(timestamps, 1):
        try:
            result = subprocess.run(
                [
                    str(ffmpeg()),
                    "-nostdin",
                    "-loglevel",
                    "error",
                    "-ss",
                    f"{timestamp:.2f}",
                    "-i",
                    str(video),
                    "-an",
                    "-frames:v",
                    "1",
                    "-vf",
                    SCALE_FILTER,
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
        except (OSError, subprocess.CalledProcessError) as exc:
            detail = (
                (exc.stderr or b"").decode("utf-8", errors="replace").strip()
                if isinstance(exc, subprocess.CalledProcessError)
                else str(exc)
            )
            raise RuntimeError(
                f"Could not extract frame at {timestamp:.2f}s from {video}: {detail}"
            ) from exc

        data = result.stdout
        if not data or not data.startswith(b"\xff\xd8"):
            raise RuntimeError(
                f"Could not extract frame at {timestamp:.2f}s from {video}: "
                "FFmpeg produced no valid JPEG"
            )
        end = data.rfind(b"\xff\xd9")
        if end == -1:
            raise RuntimeError(
                f"Could not parse frame at {timestamp:.2f}s from {video}"
            )
        frame = data[: end + 2]
        if DEBUG_SAVE_FRAMES:
            (frame_dir / f"frame_{index:06d}.jpg").write_bytes(frame)
        frames.append({"timestamp": timestamp, "data": frame})
    return frames
