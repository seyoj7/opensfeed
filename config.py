from pathlib import Path

# Directory paths
BASE_DIR = Path(__file__).resolve().parent
STORAGE_DIR = BASE_DIR / "storage"
SESSION_DIR = STORAGE_DIR / "sessions"
SESSION_DATABASE_PATH = STORAGE_DIR / "session.db"
POSTS_DATABASE_PATH = STORAGE_DIR / "posts.db"
VIDEO_DIR = STORAGE_DIR / "videos"
IMAGE_DIR = STORAGE_DIR / "images"
AUDIO_DIR = STORAGE_DIR / "audios"

# Browser configuration
HEADLESS = False
BROWSER_TIMEOUT = 10_000
