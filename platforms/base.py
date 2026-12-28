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


class RedditComment(TypedDict):
    author: str
    text: str
    score: int


class RedditPost(TypedDict):
    title: str | None
    body: str | None
    subreddit: str | None
    author: str | None
    score: int
    posting_date: str | None
    image_urls: list[str]
    video_urls: list[str | None]
    is_video: bool
    is_image: bool
    comments: list[RedditComment]


Post = XPost | InstagramPost | RedditPost


class BasePlatform(ABC):
    @abstractmethod
    def get_post_id(self, url: str) -> str:
        pass

    @abstractmethod
    async def login(self) -> None:
        pass

    @abstractmethod
    async def fetch(self, url: str) -> Post:
        pass

    @abstractmethod
    async def close(self) -> None:
        pass
