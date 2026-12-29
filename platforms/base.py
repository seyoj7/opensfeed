import asyncio
from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Literal, TypedDict

from playwright.async_api import BrowserContext, Page, StorageState
from playwright.async_api import Error as PlaywrightError

from services.browser import BrowserManager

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


class ThreadsPost(TypedDict):
    post_id: str
    username: str | None
    text: str | None
    image_urls: list[str]
    video_urls: list[str | None]
    is_video: bool
    is_image: bool
    posting_date: str | None


Post = XPost | InstagramPost | RedditPost | ThreadsPost


class BasePlatform(ABC):
    platform: str
    display_name: str
    login_url: str

    def __init__(self) -> None:
        from services.auth import SessionManager

        self.browser = BrowserManager()
        self.session = SessionManager()

    @abstractmethod
    def get_post_id(self, url: str) -> str:
        pass

    def _validate_url(self, url: str) -> None:
        self.get_post_id(url)

    @abstractmethod
    async def is_logged_in(
        self, context: BrowserContext, page: Page | None = None
    ) -> bool:
        pass

    @abstractmethod
    async def fetch_with_page(self, page: Page, url: str) -> Post:
        pass

    @asynccontextmanager
    async def _context(
        self, saved_state: StorageState | None
    ) -> AsyncGenerator[BrowserContext]:
        context = await self.browser.new_context(saved_state)
        try:
            yield context
        finally:
            await context.close()

    async def login(self) -> None:
        saved_state = self.session.load(self.platform)
        async with self._context(saved_state) as context:
            if saved_state and await self.is_logged_in(context):
                print("Already logged in")
                return
            if saved_state:
                self.session.delete(self.platform)
                await context.clear_cookies()
                print("Saved session expired; please log in again")

            page = await context.new_page()
            print("Page created")

            await page.goto(
                self.login_url,
                wait_until="domcontentloaded",
                timeout=30000,
            )
            print("Waiting for login...")

            try:
                async with asyncio.timeout(300):
                    while not await self.is_logged_in(context, page):
                        await asyncio.sleep(1)
            except TimeoutError as exc:
                raise TimeoutError(
                    f"{self.display_name} login was not detected within 5 minutes"
                ) from exc
            print("Login detected")

            await self.session.save(self.platform, context)
            print("Session saved")

    async def fetch(self, url: str) -> Post:
        self._validate_url(url)

        saved_state = self.session.load(self.platform)
        if saved_state is None:
            raise RuntimeError(f"No saved {self.display_name} session; log in first")

        try:
            async with self._context(saved_state) as context:
                if not await self.is_logged_in(context):
                    raise RuntimeError(
                        f"{self.display_name} session expired; log in again"
                    )
                page = await context.new_page()
                try:
                    return await self.fetch_with_page(page, url)
                finally:
                    await page.close()
        except PlaywrightError as exc:
            raise RuntimeError(
                f"Could not fetch {self.display_name} page: {exc}"
            ) from exc

    async def close(self) -> None:
        await self.browser.close()
        self.session.close()
