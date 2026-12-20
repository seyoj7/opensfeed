import asyncio
from urllib.parse import urlsplit

from database import Posts
from services.downloader import download_images, download_videos
from services.transcriber import transcribe_video


async def process_post(platform, url, post):
    return await asyncio.to_thread(_process_post, platform, url, post)


def _process_post(platform, url, post):
    post_id = urlsplit(url).path.strip("/").split("/")[-1]
    db = Posts()
    try:
        existing_videos, existing_images = db.get_media_paths(platform, post_id)
        video_paths = download_videos(
            post["video_urls"], platform, post_id, existing_videos
        )
        image_paths = download_images(
            post["image_urls"], platform, post_id, existing_images
        )
        record = db.save(platform, post_id, post, video_paths, image_paths)
        transcriptions = []
        record["local_audio_paths"] = []
        for index, video_path in enumerate(video_paths):
            transcription = db.get_transcription(platform, post_id, index)
            if transcription is None:
                result = transcribe_video(video_path)
                transcription = db.save_transcription(platform, post_id, index, result)
            record["local_audio_paths"].append(transcription["audio_path"])
            transcriptions.append(
                {
                    "language": transcription["language"],
                    "transcription": transcription["transcription"],
                }
            )
    finally:
        db.close()
    record["local_image_paths"] = image_paths
    record["transcriptions"] = transcriptions
    return record
