from abc import ABC, abstractmethod
from typing import Literal, TypedDict

InstagramPostType = Literal["reel", "image", "carousel"]


class XPost(TypedDict):
    username: str | None
    tweet: str | None
    quoted_tweet_id: str | None
    image_urls: list[str]
    video_urls: list[str | None]
    is_video: bool
    is_image: bool
    posting_date: str | None


class InstagramPost(TypedDict):
    username: str | None
    caption: str | None
    post_type: InstagramPostType
    image_urls: list[str]
    video_urls: list[str | None]
    is_video: bool
    is_image: bool
    posting_date: str | None


Post = XPost | InstagramPost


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
