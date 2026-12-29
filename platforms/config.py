from typing import NamedTuple


class PlatformConfig(NamedTuple):
    name: str
    home_url: str
    login_cmd: str


PLATFORMS: dict[str, PlatformConfig] = {
    "x": PlatformConfig("x", "https://x.com/home", "python main.py x login"),
    "instagram": PlatformConfig(
        "instagram", "https://www.instagram.com/", "python main.py ig login"
    ),
    "reddit": PlatformConfig(
        "reddit", "https://www.reddit.com/", "python main.py reddit login"
    ),
    "threads": PlatformConfig(
        "threads", "https://www.threads.com/", "python main.py threads login"
    ),
}

# Enabled platforms
ENABLED_PLATFORMS = ["x", "instagram", "reddit", "threads"]
