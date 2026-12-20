import json
import asyncio
import argparse
import io
import sys
from urllib.parse import urlsplit
from database import PostDatabase
from platforms.instagram import Instagram
from platforms.x import X
from services.downloader import download_images, download_videos
from services.transcriber import transcribe_video


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("platform", choices=["instagram", "x"])
    parser.add_argument("url", nargs="?", help="Instagram post/Reel or X post URL")
    args = parser.parse_args()

    platforms = {"instagram": Instagram, "x": X}

    platform = platforms[args.platform]()

    try:
        if args.url:
            post = await platform.fetch(args.url)
            post_id = urlsplit(args.url).path.strip("/").split("/")[-1]
            db = PostDatabase()
            try:
                db.connection.execute("BEGIN IMMEDIATE")
                try:
                    existing_videos, existing_images = db.get_media_paths(
                        args.platform, post_id
                    )
                    video_paths = download_videos(
                        post["video_urls"], args.platform, post_id, existing_videos
                    )
                    image_paths = download_images(
                        post["image_urls"], args.platform, post_id, existing_images
                    )
                    record = db.save(
                        args.platform, post_id, post, video_paths, image_paths
                    )
                except Exception:
                    db.connection.rollback()
                    raise
                transcriptions = []
                record["local_audio_paths"] = []
                for index, video_path in enumerate(video_paths):
                    transcription = db.get_transcription(args.platform, post_id, index)
                    if transcription is None:
                        result = transcribe_video(video_path)
                        transcription = db.save_transcription(
                            args.platform, post_id, index, result
                        )
                    record["local_audio_paths"].append(transcription["audio_path"])
                    transcriptions.append(
                        {"language": transcription["language"],
                         "transcription": transcription["transcription"]}
                    )
            finally:
                db.close()
            record["local_image_paths"] = image_paths
            record["transcriptions"] = transcriptions
            if isinstance(sys.stdout, io.TextIOWrapper):
                sys.stdout.reconfigure(encoding="utf-8")
            print(json.dumps(record, indent=4, ensure_ascii=False))
        else:
            await platform.login()
    finally:
        await platform.close()


if __name__ == "__main__":
    asyncio.run(main())
