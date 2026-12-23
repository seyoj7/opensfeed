from abc import ABC, abstractmethod
from typing import TypedDict


class Post(TypedDict):
    username: str | None
    caption: str | None
    image_urls: list[str]
    video_urls: list[str | None]
    is_video: bool
    is_image: bool
    posting_date: str | None


class BasePlatform(ABC):
    @abstractmethod
    async def login(self) -> None:
        pass

    @abstractmethod
    async def fetch(self, url: str) -> Post:
        pass

    @abstractmethod
    async def close(self) -> None:
        pass
