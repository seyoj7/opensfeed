from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import cast
from urllib.parse import urlsplit
from playwright.async_api import BrowserContext, Page, StorageState
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from platforms.base import BasePlatform, InstagramPost
from services.browser import BrowserManager
from services.auth import SessionManager

_DOM_JS = Path(__file__).with_name("instagram_dom.js").read_text(encoding="utf-8")


def _js(fn_name: str) -> str:
    return f"(arg) => {{\n{_DOM_JS}\nreturn {fn_name}(arg);\n}}"


def _parse_post_url(url: str) -> str:
    parsed = urlsplit(url)
    path = parsed.path.strip("/").split("/")
    if (
        parsed.scheme != "https"
        or parsed.hostname not in ("instagram.com", "www.instagram.com")
        or len(path) != 2
        or path[0] not in ("p", "reel")
        or not path[1]
    ):
        raise ValueError("Expected an Instagram post or Reel URL")
    return path[1]


class Instagram(BasePlatform):
    def __init__(self):
        self.browser = BrowserManager()
        self.session = SessionManager()
        self.platform = "instagram"

    def get_post_id(self, url: str) -> str:
        return _parse_post_url(url)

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

            await page.goto("https://www.instagram.com/")
            print("Waiting for login...")

            try:
                await page.locator('a[href^="/direct/inbox/"]').first.wait_for(
                    state="attached", timeout=300_000
                )
            except PlaywrightTimeoutError as exc:
                raise TimeoutError(
                    "Instagram login was not detected within 5 minutes"
                ) from exc
            print("Login detected")

            await self.session.save(self.platform, context)
            print("Session saved")

    async def is_logged_in(
        self, context: BrowserContext, page: Page | None = None
    ) -> bool:
        own_page = page is None
        if page is None:
            page = await context.new_page()
        try:
            if own_page:
                await page.goto(
                    "https://www.instagram.com/", wait_until="domcontentloaded"
                )
            await page.locator('a[href^="/direct/inbox/"]').first.wait_for(
                state="attached", timeout=5000 if own_page else 1000
            )
            return True
        except PlaywrightTimeoutError:
            return False
        finally:
            if own_page:
                await page.close()

    async def fetch_with_page(self, page: Page, url: str) -> InstagramPost:
        shortcode = _parse_post_url(url)
        try:
            response = await page.goto(url, wait_until="domcontentloaded")
            if response is not None and not response.ok:
                raise RuntimeError(f"Instagram returned HTTP {response.status}")
            if "/accounts/login" in page.url:
                raise RuntimeError("Instagram session expired; log in again")
            if "/reels/" not in page.url:
                try:
                    await page.locator("article").first.wait_for(
                        state="attached", timeout=10_000
                    )
                except PlaywrightTimeoutError:
                    pass

            post = cast(
                InstagramPost | None,
                await page.evaluate(_js("extractPost"), shortcode),
            )
            if not post or not any(post.values()):
                raise RuntimeError("Instagram post data was not found on the page")
            return post
        except PlaywrightError as exc:
            raise RuntimeError(f"Could not fetch Instagram page: {exc}") from exc

    async def fetch(self, url: str) -> InstagramPost:
        _parse_post_url(url)

        saved_state = self.session.load(self.platform)
        if saved_state is None:
            raise RuntimeError("No saved Instagram session; log in first")

        try:
            async with self._context(saved_state) as context:
                if not await self.is_logged_in(context):
                    raise RuntimeError("Instagram session expired; log in again")
                page = await context.new_page()
                try:
                    return await self.fetch_with_page(page, url)
                finally:
                    await page.close()
        except PlaywrightError as exc:
            raise RuntimeError(f"Could not fetch Instagram page: {exc}") from exc

    async def close(self) -> None:
        await self.browser.close()
        self.session.close()
