import os
import shutil
import subprocess
from pathlib import Path
from typing import NotRequired, TypedDict, cast
from dotenv import load_dotenv
from groq import APIConnectionError, APIError, APIStatusError, Groq, RateLimitError

from config import BASE_DIR


class TranscriptSegment(TypedDict):
    start: NotRequired[float]
    end: NotRequired[float]
    text: str


class TranscriptionResult(TypedDict):
    language: str
    transcription: str
    segments: list[TranscriptSegment]


def transcribe_video(video_path: Path | str) -> TranscriptionResult | None:
    audio = extract_audio(video_path)
    if audio is None:
        return None
    return transcribe_audio(audio)


def _has_audio_stream(video: Path | str) -> bool:
    ffprobe = BASE_DIR / "bin" / "ffprobe.exe"
    if not ffprobe.is_file():
        ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise RuntimeError("FFprobe is not available")

    try:
        result = subprocess.run(
            [
                str(ffprobe),
                "-v",
                "error",
                "-select_streams",
                "a:0",
                "-show_entries",
                "stream=index",
                "-of",
                "csv=p=0",
                str(video),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        detail = (
            (exc.stderr or "").strip()
            if isinstance(exc, subprocess.CalledProcessError)
            else str(exc)
        )
        raise RuntimeError(
            f"Could not inspect audio streams in {video}: {detail}"
        ) from exc
    return bool(result.stdout.strip())


def extract_audio(video_path: Path | str) -> bytes | None:
    video = Path(video_path)
    if not video.is_file():
        raise FileNotFoundError(f"Video not found: {video}")
    if not _has_audio_stream(video):
        return None

    ffmpeg = BASE_DIR / "bin" / "ffmpeg.exe"
    if not ffmpeg.is_file():
        ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError(
            "Place ffmpeg.exe in the project's bin folder or add FFmpeg to PATH"
        )

    try:
        result = subprocess.run(
            [
                str(ffmpeg),
                "-nostdin",
                "-loglevel",
                "error",
                "-i",
                str(video),
                "-vn",
                "-map",
                "0:a:0",
                "-ac",
                "2",
                "-ar",
                "16000",
                "-c:a",
                "libmp3lame",
                "-b:a",
                "64k",
                "-f",
                "mp3",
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
        raise RuntimeError(f"Could not extract audio from {video}: {detail}") from exc
    if not result.stdout:
        raise RuntimeError(
            f"Could not extract audio from {video}: FFmpeg produced no audio"
        )
    return result.stdout


def transcribe_audio(audio: bytes) -> TranscriptionResult:
    load_dotenv(BASE_DIR / ".env")
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise RuntimeError("GROQ_API_KEY is required to transcribe videos")

    try:
        with Groq(api_key=api_key) as client:
            response = client.audio.transcriptions.create(
                file=("audio.mp3", audio, "audio/mpeg"),
                model="whisper-large-v3",
                response_format="verbose_json",
                timestamp_granularities=["segment"],
            )
    except RateLimitError as exc:
        raise RuntimeError(
            "Groq transcription rate limit reached; try again later"
        ) from exc
    except APIStatusError as exc:
        raise RuntimeError(
            f"Groq transcription failed (HTTP {exc.status_code}): {exc}"
        ) from exc
    except APIConnectionError as exc:
        raise RuntimeError(
            f"Could not connect to Groq for transcription: {exc}"
        ) from exc
    except APIError as exc:
        raise RuntimeError(f"Groq transcription failed: {exc}") from exc

    result = response.to_dict(mode="json")
    text = result.get("text")
    language = result.get("language")
    if not isinstance(text, str) or not isinstance(language, str):
        raise RuntimeError("Groq transcription did not include text and language")
    raw_segments = result.get("segments")
    segments: list[TranscriptSegment] = []
    if isinstance(raw_segments, list):
        for seg in cast(list[object], raw_segments):
            if not isinstance(seg, dict):
                continue
            seg_dict = cast(dict[str, object], seg)
            no_speech_prob = seg_dict.get("no_speech_prob")
            if (
                no_speech_prob is not None
                and float(cast(float | int | str, no_speech_prob)) > 0.6
            ):
                continue
            seg_text = seg_dict.get("text")
            seg_start = seg_dict.get("start")
            seg_end = seg_dict.get("end")
            if (
                isinstance(seg_text, str)
                and seg_start is not None
                and seg_end is not None
            ):
                segments.append(
                    {
                        "start": round(float(cast(float | int | str, seg_start)), 2),
                        "end": round(float(cast(float | int | str, seg_end)), 2),
                        "text": seg_text.strip(),
                    }
                )
    if not segments and text.strip():
        segments = [{"text": text.strip()}]
    return {
        "language": language,
        "transcription": text,
        "segments": segments,
    }
