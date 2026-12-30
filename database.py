import json
import sqlite3
from typing import Any, NotRequired, TypedDict, cast
from config import DATABASE_PATH
from platforms.base import InstagramPost, RedditPost, ThreadsPost, XPost
from services.transcriber import TranscriptionResult, TranscriptSegment


class StoredTranscription(TypedDict):
    language: str
    transcription: str
    segments: NotRequired[list[TranscriptSegment]]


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
            CREATE TABLE IF NOT EXISTS x_posts (
                post_id TEXT PRIMARY KEY,
                username TEXT,
                tweet TEXT,
                quoted_tweet_id TEXT,
                posting_date TEXT,
                image_urls TEXT NOT NULL,
                video_urls TEXT NOT NULL,
                local_video_paths TEXT NOT NULL,
                local_image_paths TEXT NOT NULL DEFAULT '[]',
                transcriptions TEXT NOT NULL DEFAULT '[]'
            )
            """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS instagram_posts (
                post_id TEXT PRIMARY KEY,
                username TEXT,
                caption TEXT,
                post_type TEXT NOT NULL,
                posting_date TEXT,
                image_urls TEXT NOT NULL,
                video_urls TEXT NOT NULL,
                local_video_paths TEXT NOT NULL,
                local_image_paths TEXT NOT NULL DEFAULT '[]',
                transcriptions TEXT NOT NULL DEFAULT '[]'
            )
            """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS reddit_posts (
                post_id TEXT PRIMARY KEY,
                title TEXT,
                body TEXT,
                subreddit TEXT,
                author TEXT,
                score INTEGER,
                posting_date TEXT,
                image_urls TEXT NOT NULL,
                video_urls TEXT NOT NULL,
                local_video_paths TEXT NOT NULL,
                local_image_paths TEXT NOT NULL DEFAULT '[]',
                comments TEXT NOT NULL DEFAULT '[]',
                transcriptions TEXT NOT NULL DEFAULT '[]'
            )
            """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS threads_posts (
                post_id TEXT PRIMARY KEY,
                username TEXT,
                text TEXT,
                posting_date TEXT,
                image_urls TEXT NOT NULL,
                video_urls TEXT NOT NULL,
                local_video_paths TEXT NOT NULL,
                local_image_paths TEXT NOT NULL DEFAULT '[]',
                transcriptions TEXT NOT NULL DEFAULT '[]'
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


class _PlatformPosts:
    _table: str
    _platform: str

    def __init__(self):
        self.connection = _connect()
        initialize_database(self.connection)

    def get_media_paths(self, post_id: str) -> tuple[list[str | None], list[str]]:
        row = self.connection.execute(
            f"SELECT local_video_paths, local_image_paths FROM {self._table} WHERE post_id = ?",
            (post_id,),
        ).fetchone()
        if not row:
            return ([], [])
        return (
            cast(list[str | None], json.loads(row[0])),
            cast(list[str], json.loads(row[1])),
        )

    def _existing_transcriptions(self, post_id: str) -> str:
        row = self.connection.execute(
            f"SELECT transcriptions FROM {self._table} WHERE post_id = ?",
            (post_id,),
        ).fetchone()
        return row[0] if row else "[]"

    def get_transcription(
        self, post_id: str, video_index: int
    ) -> StoredTranscription | None:
        row = self.connection.execute(
            f"SELECT transcriptions FROM {self._table} WHERE post_id = ?",
            (post_id,),
        ).fetchone()
        if row is None:
            return None
        transcriptions = cast(list[StoredTranscription | None], json.loads(row[0]))
        if video_index >= len(transcriptions) or transcriptions[video_index] is None:
            return None
        return transcriptions[video_index]

    def save_transcription(
        self,
        post_id: str,
        video_index: int,
        result: TranscriptionResult,
    ) -> TranscriptionResult:
        row = self.connection.execute(
            f"SELECT transcriptions FROM {self._table} WHERE post_id = ?",
            (post_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"Post not found: {self._platform}/{post_id}")
        transcriptions = json.loads(row[0])
        while len(transcriptions) <= video_index:
            transcriptions.append(None)
        transcriptions[video_index] = {
            "language": result["language"],
            "transcription": result["transcription"],
            "segments": result["segments"],
        }
        self.connection.execute(
            f"UPDATE {self._table} SET transcriptions = ? WHERE post_id = ?",
            (json.dumps(transcriptions, ensure_ascii=False), post_id),
        )
        self.connection.commit()
        return result

    def close(self) -> None:
        self.connection.close()


class XPosts(_PlatformPosts):
    _table = "x_posts"
    _platform = "x"

    def save(
        self,
        post_id: str,
        post: XPost,
        video_paths: list[str | None],
        image_paths: list[str],
    ) -> dict[str, Any]:
        transcriptions = self._existing_transcriptions(post_id)
        record: dict[str, Any] = {
            "platform": self._platform,
            "post_id": post_id,
            **post,
            "local_video_paths": video_paths,
        }
        self.connection.execute(
            """INSERT OR REPLACE INTO x_posts
               (post_id, username, tweet, quoted_tweet_id, posting_date,
                image_urls, video_urls, local_video_paths, local_image_paths,
                transcriptions)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                post_id,
                post["username"],
                post["tweet"],
                post["quoted_tweet_id"],
                post["posting_date"],
                json.dumps(post["image_urls"], ensure_ascii=False),
                json.dumps(post["video_urls"], ensure_ascii=False),
                json.dumps(video_paths, ensure_ascii=False),
                json.dumps(image_paths, ensure_ascii=False),
                transcriptions,
            ),
        )
        self.connection.commit()
        return record


class InstagramPosts(_PlatformPosts):
    _table = "instagram_posts"
    _platform = "instagram"

    def save(
        self,
        post_id: str,
        post: InstagramPost,
        video_paths: list[str | None],
        image_paths: list[str],
    ) -> dict[str, Any]:
        transcriptions = self._existing_transcriptions(post_id)
        record: dict[str, Any] = {
            "platform": self._platform,
            "post_id": post_id,
            **post,
            "local_video_paths": video_paths,
        }
        self.connection.execute(
            """INSERT OR REPLACE INTO instagram_posts
               (post_id, username, caption, post_type, posting_date,
                image_urls, video_urls, local_video_paths, local_image_paths,
                transcriptions)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                post_id,
                post["username"],
                post["caption"],
                post["post_type"],
                post["posting_date"],
                json.dumps(post["image_urls"], ensure_ascii=False),
                json.dumps(post["video_urls"], ensure_ascii=False),
                json.dumps(video_paths, ensure_ascii=False),
                json.dumps(image_paths, ensure_ascii=False),
                transcriptions,
            ),
        )
        self.connection.commit()
        return record


class RedditPosts(_PlatformPosts):
    _table = "reddit_posts"
    _platform = "reddit"

    def save(
        self,
        post_id: str,
        post: RedditPost,
        video_paths: list[str | None],
        image_paths: list[str],
    ) -> dict[str, Any]:
        transcriptions = self._existing_transcriptions(post_id)
        record: dict[str, Any] = {
            "platform": self._platform,
            "post_id": post_id,
            **post,
            "local_video_paths": video_paths,
        }
        self.connection.execute(
            """INSERT OR REPLACE INTO reddit_posts
               (post_id, title, body, subreddit, author, score, posting_date,
                image_urls, video_urls, local_video_paths, local_image_paths,
                comments, transcriptions)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                post_id,
                post["title"],
                post["body"],
                post["subreddit"],
                post["author"],
                post["score"],
                post["posting_date"],
                json.dumps(post["image_urls"], ensure_ascii=False),
                json.dumps(post["video_urls"], ensure_ascii=False),
                json.dumps(video_paths, ensure_ascii=False),
                json.dumps(image_paths, ensure_ascii=False),
                json.dumps(post["comments"], ensure_ascii=False),
                transcriptions,
            ),
        )
        self.connection.commit()
        return record


class ThreadsPosts(_PlatformPosts):
    _table = "threads_posts"
    _platform = "threads"

    def save(
        self,
        post_id: str,
        post: ThreadsPost,
        video_paths: list[str | None],
        image_paths: list[str],
    ) -> dict[str, Any]:
        transcriptions = self._existing_transcriptions(post_id)
        record: dict[str, Any] = {
            "platform": self._platform,
            "post_id": post_id,
            **post,
            "local_video_paths": video_paths,
        }
        self.connection.execute(
            """INSERT OR REPLACE INTO threads_posts
               (post_id, username, text, posting_date,
                image_urls, video_urls, local_video_paths, local_image_paths,
                transcriptions)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                post_id,
                post["username"],
                post["text"],
                post["posting_date"],
                json.dumps(post["image_urls"], ensure_ascii=False),
                json.dumps(post["video_urls"], ensure_ascii=False),
                json.dumps(video_paths, ensure_ascii=False),
                json.dumps(image_paths, ensure_ascii=False),
                transcriptions,
            ),
        )
        self.connection.commit()
        return record
