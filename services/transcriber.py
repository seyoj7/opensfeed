import os
import shutil
import subprocess
from pathlib import Path
from dotenv import load_dotenv
from groq import APIConnectionError, APIError, APIStatusError, Groq, RateLimitError

from config import BASE_DIR


def transcribe_video(video_path):
    audio = extract_audio(video_path)
    if audio is None:
        return None
    return transcribe_audio(audio)


def _has_audio_stream(video):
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
        raise RuntimeError(f"Could not inspect audio streams in {video}: {detail}") from exc
    return bool(result.stdout.strip())


def extract_audio(video_path):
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


def transcribe_audio(audio):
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
    if not isinstance(result.get("text"), str) or not isinstance(
        result.get("language"), str
    ):
        raise RuntimeError("Groq transcription did not include text and language")
    segments = [
        {
            "start": round(float(seg["start"]), 2),
            "end": round(float(seg["end"]), 2),
            "text": seg["text"].strip(),
        }
        for seg in (result.get("segments") or [])
        if isinstance(seg, dict)
        and isinstance(seg.get("text"), str)
        and seg.get("start") is not None
        and seg.get("end") is not None
    ]
    if not segments and result["text"].strip():
        segments = [{"text": result["text"].strip()}]
    return {
        "language": result["language"],
        "transcription": result["text"],
        "segments": segments,
    }
