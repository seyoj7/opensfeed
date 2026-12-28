from pathlib import Path
from typing import cast
from urllib.parse import urlsplit
from playwright.async_api import BrowserContext, Page
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from platforms.base import BasePlatform, InstagramPost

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
    platform = "instagram"
    display_name = "Instagram"
    login_url = "https://www.instagram.com/"

    def get_post_id(self, url: str) -> str:
        return _parse_post_url(url)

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
