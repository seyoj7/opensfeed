import os
import shutil
import subprocess
from pathlib import Path
from dotenv import load_dotenv
from groq import APIConnectionError, APIError, APIStatusError, Groq, RateLimitError

from config import BASE_DIR


def transcribe_video(video_path):
    return transcribe_audio(extract_audio(video_path))


def extract_audio(video_path):
    video = Path(video_path)
    if not video.is_file():
        raise FileNotFoundError(f"Video not found: {video}")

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
    return {
        "language": result["language"],
        "transcription": result["text"],
    }
