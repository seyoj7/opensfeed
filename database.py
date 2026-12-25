import json
import sqlite3
from typing import Any, TypedDict, cast
from config import DATABASE_PATH
from platforms.base import Post
from services.transcriber import TranscriptionResult


class StoredTranscription(TypedDict):
    language: str
    transcription: str


def _connect() -> sqlite3.Connection:
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(DATABASE_PATH, timeout=300)


def initialize_database(connection: sqlite3.Connection) -> None:
    with connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                platform TEXT PRIMARY KEY,
                storage_state TEXT NOT NULL,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS posts (
                platform TEXT NOT NULL,
                post_id TEXT NOT NULL,
                username TEXT,
                caption TEXT,
                posting_date TEXT,
                image_urls TEXT NOT NULL,
                video_urls TEXT NOT NULL,
                local_video_paths TEXT NOT NULL,
                local_image_paths TEXT NOT NULL DEFAULT '[]',
                transcriptions TEXT NOT NULL DEFAULT '[]',
                PRIMARY KEY (platform, post_id)
            )
            """)


class Sessions:
    def __init__(self):
        self.connection = _connect()
        self.create_tables()

    def create_tables(self):
        initialize_database(self.connection)

    def close(self):
        self.connection.close()


class Posts:
    def __init__(self):
        self.connection = _connect()
        initialize_database(self.connection)

    def get_media_paths(
        self, platform: str, post_id: str
    ) -> tuple[list[str | None], list[str]]:
        row = self.connection.execute(
            """SELECT local_video_paths, local_image_paths FROM posts
               WHERE platform = ? AND post_id = ?""",
            (platform, post_id),
        ).fetchone()
        if not row:
            return ([], [])
        return (
            cast(list[str | None], json.loads(row[0])),
            cast(list[str], json.loads(row[1])),
        )

    def save(
        self,
        platform: str,
        post_id: str,
        post: Post,
        video_paths: list[str | None],
        image_paths: list[str],
    ) -> dict[str, Any]:
        existing = self.connection.execute(
            "SELECT transcriptions FROM posts WHERE platform = ? AND post_id = ?",
            (platform, post_id),
        ).fetchone()
        record: dict[str, Any] = {
            "platform": platform,
            "post_id": post_id,
            **post,
            "local_video_paths": video_paths,
        }
        self.connection.execute(
            """INSERT OR REPLACE INTO posts
               (platform, post_id, username, caption, posting_date,
                image_urls, video_urls, local_video_paths, local_image_paths,
                transcriptions)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                platform,
                post_id,
                post["username"],
                post["caption"],
                post["posting_date"],
                json.dumps(post["image_urls"], ensure_ascii=False),
                json.dumps(post["video_urls"], ensure_ascii=False),
                json.dumps(video_paths, ensure_ascii=False),
                json.dumps(image_paths, ensure_ascii=False),
                existing[0] if existing else "[]",
            ),
        )
        self.connection.commit()
        return record

    def close(self) -> None:
        self.connection.close()

    def get_transcription(
        self, platform: str, post_id: str, video_index: int
    ) -> StoredTranscription | None:
        row = self.connection.execute(
            """SELECT transcriptions FROM posts
               WHERE platform = ? AND post_id = ?""",
            (platform, post_id),
        ).fetchone()
        if row is None:
            return None
        transcriptions = cast(list[StoredTranscription | None], json.loads(row[0]))
        if video_index >= len(transcriptions) or transcriptions[video_index] is None:
            return None
        return transcriptions[video_index]

    def save_transcription(
        self,
        platform: str,
        post_id: str,
        video_index: int,
        result: TranscriptionResult,
    ) -> TranscriptionResult:
        row = self.connection.execute(
            """SELECT transcriptions FROM posts
               WHERE platform = ? AND post_id = ?""",
            (platform, post_id),
        ).fetchone()
        if row is None:
            raise ValueError(f"Post not found: {platform}/{post_id}")
        transcriptions = json.loads(row[0])
        while len(transcriptions) <= video_index:
            transcriptions.append(None)
        transcriptions[video_index] = {
            "language": result["language"], "transcription": result["transcription"]
        }
        self.connection.execute(
            """UPDATE posts SET transcriptions = ?
               WHERE platform = ? AND post_id = ?""",
            (
                json.dumps(transcriptions, ensure_ascii=False),
                platform, post_id,
            ),
        )
        self.connection.commit()
        return result
