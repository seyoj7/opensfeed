import asyncio
import logging
from typing import Any, cast

from platforms.config import PLATFORMS
from database import InstagramPosts, RedditPosts, ThreadsPosts, XPosts
from services.downloader import download_images, download_videos
from services.frames import Frame, extract_frames
from services.transcriber import transcribe_video

PLATFORM_DATABASES: dict[
    str, type[XPosts | InstagramPosts | RedditPosts | ThreadsPosts]
] = {
    "x": XPosts,
    "instagram": InstagramPosts,
    "reddit": RedditPosts,
    "threads": ThreadsPosts,
}


async def process_post(platform: str, post_id: str, post: Any) -> dict[str, Any]:
    return await asyncio.to_thread(_process_post, platform, post_id, post)


async def process_post_with_frames(
    platform: str, post_id: str, post: Any
) -> tuple[dict[str, Any], list[list[Frame]]]:
    frames_by_video: list[list[Frame]] = []
    record = await asyncio.to_thread(
        _process_post, platform, post_id, post, frames_by_video
    )
    return record, frames_by_video


def _process_post(
    platform: str,
    post_id: str,
    post: Any,
    frames_by_video: list[list[Frame]] | None = None,
) -> dict[str, Any]:
    if platform not in PLATFORMS:
        raise ValueError(f"Unsupported platform: {platform}")
    db_cls = PLATFORM_DATABASES[platform]
    db = db_cls()
    try:
        existing_videos, existing_images = db.get_media_paths(post_id)
        if post["is_video"] and not any(post["video_urls"]):
            logging.warning(
                "Video detected in %s/%s, but no downloadable video URL was found; "
                "skipping video download, frames, and transcription",
                platform,
                post_id,
            )
        video_paths = download_videos(
            post["video_urls"], platform, post_id, existing_videos
        )
        image_paths = download_images(
            post["image_urls"], platform, post_id, existing_images
        )
        record = cast(Any, db).save(post_id, post, video_paths, image_paths)
        transcriptions: list[dict[str, Any] | None] = []
        for index, video_path in enumerate(video_paths):
            if video_path is None:
                transcriptions.append(None)
                if frames_by_video is not None:
                    frames_by_video.append([])
                continue
            extracted_frames: list[Frame] = []
            try:
                extracted_frames = list(extract_frames(video_path))
            except (OSError, RuntimeError) as exc:
                logging.warning("Could not extract frames from %s: %s", video_path, exc)
            if frames_by_video is not None:
                frames_by_video.append(extracted_frames)
            transcription = db.get_transcription(post_id, index)
            if transcription is None:
                result = transcribe_video(video_path)
                if result is None:
                    transcriptions.append(None)
                    continue
                db.save_transcription(post_id, index, result)
                transcriptions.append(
                    {
                        "language": result["language"],
                        "segments": result["segments"],
                    }
                )
            else:
                segments = transcription.get("segments")
                if segments is None:
                    text = transcription["transcription"].strip()
                    segments = [{"text": text}] if text else []
                transcriptions.append(
                    {
                        "language": transcription["language"],
                        "segments": segments,
                    }
                )
    finally:
        db.close()
    record["local_image_paths"] = image_paths
    record["transcriptions"] = transcriptions
    return record
