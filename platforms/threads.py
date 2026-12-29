import re
from pathlib import Path
from typing import cast
from urllib.parse import urlsplit

from playwright.async_api import BrowserContext, Page, Response
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from platforms.base import BasePlatform, ThreadsPost

_THREADS_HOSTS = ("threads.net", "www.threads.net", "threads.com", "www.threads.com")
_POST_URL_RE = re.compile(r"/post/[^/?#]+")
_DOM_JS = Path(__file__).with_name("threads_dom.js").read_text(encoding="utf-8")


def _js(fn_name: str) -> str:
    return f"(arg) => {{\n{_DOM_JS}\nreturn {fn_name}(arg);\n}}"


def _validate_threads_url(url: str) -> tuple[str, list[str]]:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or host not in _THREADS_HOSTS:
        raise ValueError("Expected a Threads post URL")
    return host, parsed.path.strip("/").split("/")


def _is_share_path(path: list[str]) -> bool:
    return len(path) == 2 and path[0] == "share" and bool(path[1])


def _post_id_from_path(path: list[str]) -> str:
    if (
        len(path) != 3
        or not path[0].startswith("@")
        or len(path[0]) <= 1
        or path[1] != "post"
        or not path[2]
    ):
        raise ValueError("Expected a Threads post URL")
    return path[2]


def get_post_id(url: str) -> str:
    _, path = _validate_threads_url(url)
    return _post_id_from_path(path)


def _is_video_response(resp: Response) -> bool:
    if not resp.ok:
        return False
    parsed = urlsplit(resp.url)
    host = (parsed.hostname or "").lower()
    if not (host.endswith("fbcdn.net") or host.endswith("cdninstagram.com")):
        return False
    content_type = resp.headers.get("content-type", "").lower()
    path = parsed.path.lower()
    return (
        path.endswith((".mp4", ".m3u8"))
        or "video/" in content_type
        or "mpegurl" in content_type
    )


class Threads(BasePlatform):
    platform = "threads"
    display_name = "Threads"
    login_url = "https://www.threads.com/login"

    def _validate_url(self, url: str) -> None:
        _, path = _validate_threads_url(url)
        if not _is_share_path(path):
            _post_id_from_path(path)

    def get_post_id(self, url: str) -> str:
        return get_post_id(url)

    async def is_logged_in(
        self, context: BrowserContext, page: Page | None = None
    ) -> bool:
        cookies = await context.cookies(
            ["https://www.threads.com/", "https://www.threads.net/"]
        )
        if not any(
            cookie.get("name") == "sessionid" and cookie.get("value")
            for cookie in cookies
        ):
            return False

        own_page = page is None
        if page is None:
            page = await context.new_page()
        try:
            if own_page:
                await page.goto(
                    "https://www.threads.com/", wait_until="domcontentloaded"
                )
            await page.locator(
                'a[href="/activity"], svg[aria-label="Create"]'
            ).first.wait_for(state="attached", timeout=5000 if own_page else 1000)
            return True
        except PlaywrightTimeoutError:
            return not await page.locator('a[href^="/login"]').count()
        finally:
            if own_page:
                await page.close()

    async def fetch_with_page(self, page: Page, url: str) -> ThreadsPost:
        self._validate_url(url)
        recorded_video_urls: list[str] = []

        def record_media(resp: Response) -> None:
            if _is_video_response(resp) and resp.url not in recorded_video_urls:
                recorded_video_urls.append(resp.url)

        page.on("response", record_media)
        try:
            response = await page.goto(url, wait_until="domcontentloaded")
            if response is not None and not response.ok:
                raise RuntimeError(f"Threads returned HTTP {response.status}")
            if "/login" in page.url:
                raise RuntimeError("Threads session expired; log in again")

            if not _POST_URL_RE.search(page.url):
                try:
                    await page.wait_for_url(_POST_URL_RE, timeout=10_000)
                except PlaywrightTimeoutError as exc:
                    raise RuntimeError(
                        "Threads share link did not redirect to a post"
                    ) from exc

            _, final_path = _validate_threads_url(page.url)
            if _is_share_path(final_path):
                raise RuntimeError("Threads share link did not redirect to a post")
            shortcode = _post_id_from_path(final_path)

            try:
                await page.locator(
                    'article, [data-pressable-container="true"]'
                ).first.wait_for(state="attached", timeout=10_000)
            except PlaywrightTimeoutError:
                pass

            post = cast(
                ThreadsPost | None,
                await page.evaluate(_js("extractPost"), shortcode),
            )
            if not post or not any(post.values()):
                raise RuntimeError("Threads post data was not found on the page")

            if not any(post["video_urls"]) and recorded_video_urls:
                post["video_urls"] = list(recorded_video_urls)
                post["is_video"] = True

            post["post_id"] = shortcode
            return post
        except PlaywrightError as exc:
            raise RuntimeError(f"Could not fetch Threads page: {exc}") from exc
        finally:
            page.remove_listener("response", record_media)
