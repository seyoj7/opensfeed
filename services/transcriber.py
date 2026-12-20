import os
import shutil
import subprocess
from pathlib import Path
from dotenv import load_dotenv
from groq import APIConnectionError, APIError, APIStatusError, Groq, RateLimitError

from config import AUDIO_DIR, BASE_DIR


def transcribe_video(video_path):
    audio = extract_audio(video_path)
    return {"audio_path": str(audio), **transcribe_audio(audio)}


def extract_audio(video_path):

    video = Path(video_path)
    if not video.is_file():
        raise FileNotFoundError(f"Video not found: {video}")

    ffmpeg = BASE_DIR / "bin" / "ffmpeg.exe"
    if not ffmpeg.is_file():
        ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("Place ffmpeg.exe in the project's bin folder or add FFmpeg to PATH")

    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    audio = AUDIO_DIR / f"{video.stem}.mp3"
    if not audio.is_file():
        try:
            subprocess.run(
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
                    "1",
                    "-ar",
                    "16000",
                    "-c:a",
                    "libmp3lame",
                    "-b:a",
                    "64k",
                    str(audio),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
        except (OSError, subprocess.CalledProcessError) as exc:
            audio.unlink(missing_ok=True)
            detail = (
                exc.stderr.strip()
                if isinstance(exc, subprocess.CalledProcessError)
                else str(exc)
            )
            raise RuntimeError(
                f"Could not extract audio from {video}: {detail}"
            ) from exc
    return audio


def transcribe_audio(audio_path):
    load_dotenv(BASE_DIR / ".env")
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise RuntimeError("GROQ_API_KEY is required to transcribe videos")

    audio = Path(audio_path)
    try:
        with audio.open("rb") as file, Groq(api_key=api_key) as client:
            response = client.audio.transcriptions.create(
                file=file,
                model="whisper-large-v3-turbo",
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
    except OSError as exc:
        raise RuntimeError(f"Could not read audio file {audio}: {exc}") from exc

    result = response.to_dict(mode="json")
    if (
        not isinstance(result.get("text"), str)
        or not isinstance(result.get("language"), str)
    ):
        raise RuntimeError("Groq transcription did not include text and language")
    return {
        "language": result["language"],
        "transcription": result["text"],
    }
