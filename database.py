import json
import sqlite3
from config import POSTS_DATABASE_PATH, SESSION_DATABASE_PATH


class Database:
    def __init__(self):
        SESSION_DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)

        self.connection = sqlite3.connect(SESSION_DATABASE_PATH)
        self.create_tables()

    def create_tables(self):
        self.connection.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                platform TEXT PRIMARY KEY,
                storage_state TEXT NOT NULL,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """)
        self.connection.commit()

    def close(self):
        self.connection.close()


class PostDatabase:
    def __init__(self):
        POSTS_DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(POSTS_DATABASE_PATH, timeout=300)
        self.connection.execute("""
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
                local_audio_paths TEXT NOT NULL DEFAULT '[]',
                transcriptions TEXT NOT NULL DEFAULT '[]',
                PRIMARY KEY (platform, post_id)
            )
            """)
        columns = {row[1] for row in self.connection.execute("PRAGMA table_info(posts)")}
        for name in ("local_image_paths", "local_audio_paths", "transcriptions"):
            if name not in columns:
                self.connection.execute(
                    f"ALTER TABLE posts ADD COLUMN {name} TEXT NOT NULL DEFAULT '[]'"
                )
        if self.connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'transcriptions'"
        ).fetchone():
            rows = self.connection.execute(
                """SELECT platform, post_id, video_index, audio_path, language, transcription
                   FROM transcriptions ORDER BY platform, post_id, video_index"""
            ).fetchall()
            for platform, post_id, index, audio_path, language, transcription in rows:
                self.save_transcription(
                    platform, post_id, index,
                    {"audio_path": audio_path, "language": language,
                     "transcription": json.loads(transcription)["text"]},
                )
            self.connection.execute("DROP TABLE transcriptions")
        self.connection.commit()

    def get_media_paths(self, platform, post_id):
        row = self.connection.execute(
            """SELECT local_video_paths, local_image_paths FROM posts
               WHERE platform = ? AND post_id = ?""",
            (platform, post_id),
        ).fetchone()
        return tuple(map(json.loads, row)) if row else ([], [])

    def save(self, platform, post_id, post, video_paths, image_paths):
        existing = self.connection.execute(
            "SELECT local_audio_paths, transcriptions FROM posts WHERE platform = ? AND post_id = ?",
            (platform, post_id),
        ).fetchone() or ("[]", "[]")
        record = {
            "platform": platform,
            "post_id": post_id,
            **post,
            "local_video_paths": video_paths,
        }
        self.connection.execute(
            """INSERT OR REPLACE INTO posts
               (platform, post_id, username, caption, posting_date,
                image_urls, video_urls, local_video_paths, local_image_paths,
                local_audio_paths, transcriptions)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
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
                *existing,
            ),
        )
        self.connection.commit()
        return record

    def close(self):
        self.connection.close()

    def get_transcription(self, platform, post_id, video_index):
        row = self.connection.execute(
            """SELECT local_audio_paths, transcriptions FROM posts
               WHERE platform = ? AND post_id = ?""",
            (platform, post_id),
        ).fetchone()
        if row is None:
            return None
        audio_paths, transcriptions = map(json.loads, row)
        if video_index >= len(transcriptions) or transcriptions[video_index] is None:
            return None
        return {
            "audio_path": audio_paths[video_index],
            **transcriptions[video_index],
        }

    def save_transcription(self, platform, post_id, video_index, result):
        row = self.connection.execute(
            """SELECT local_audio_paths, transcriptions FROM posts
               WHERE platform = ? AND post_id = ?""",
            (platform, post_id),
        ).fetchone()
        if row is None:
            raise ValueError(f"Post not found: {platform}/{post_id}")
        audio_paths, transcriptions = map(json.loads, row)
        while len(transcriptions) <= video_index:
            audio_paths.append(None)
            transcriptions.append(None)
        audio_paths[video_index] = result["audio_path"]
        transcriptions[video_index] = {
            "language": result["language"], "transcription": result["transcription"]
        }
        self.connection.execute(
            """UPDATE posts SET local_audio_paths = ?, transcriptions = ?
               WHERE platform = ? AND post_id = ?""",
            (
                json.dumps(audio_paths, ensure_ascii=False),
                json.dumps(transcriptions, ensure_ascii=False),
                platform, post_id,
            ),
        )
        self.connection.commit()
        return result
