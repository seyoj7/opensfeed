from pathlib import Path

# Directory paths
BASE_DIR = Path(__file__).resolve().parent
STORAGE_DIR = BASE_DIR / "storage"
SESSION_DIR = STORAGE_DIR / "sessions"
DATABASE_PATH = STORAGE_DIR / "opensfeed.db"
VIDEO_DIR = STORAGE_DIR / "videos"
IMAGE_DIR = STORAGE_DIR / "images"
MAX_VIDEO_DURATION_SECONDS = 300
FRAMES_DIR = STORAGE_DIR / "frames"
DEBUG_SAVE_FRAMES = False

# Browser configuration
HEADLESS = False
BROWSER_TIMEOUT = 10_000
WINDOW_SIZE = (1280, 820)

# Enabled platforms
ENABLED_PLATFORMS = ["x", "instagram", "reddit"]