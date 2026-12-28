import asyncio
import re
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from http.client import HTTPMessage
from pathlib import Path
from typing import IO, TypedDict, cast
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.error import HTTPError, URLError
from playwright.async_api import BrowserContext, Page, Response, StorageState
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from platforms.base import BasePlatform, XPost
from services.browser import BrowserManager
from services.auth import SessionManager

_M3U8_RE = re.compile(r"/pl/[^/]+\.m3u8(?:\?|$)")
_M3U8_URL_RE = re.compile(
    r"https://video\.twimg\.com/[^\"'\\\s<>]+/pl/[^/\"'\\\s<>]+\.m3u8(?:\?[^\"'\\\s<>]+)?"
)
_VIDEO_ID_RE = re.compile(
    r"/(?:ext_tw_video(?:_thumb)?|amplify_video(?:_thumb)?|tweet_video(?:_thumb)?)/(\d+)/"
)
_DOM_JS = Path(__file__).with_name("x_dom.js").read_text(encoding="utf-8")


def _js(fn_name: str) -> str:
    return f"(args) => {{\n{_DOM_JS}\nreturn {fn_name}(args);\n}}"


def _video_id_from_url(url: str | None) -> str | None:
    if not url:
        return None
    match = _VIDEO_ID_RE.search(urlsplit(url).path)
    return match.group(1) if match else None


class _Player(TypedDict):
    index: int
    src: str | None
    poster: str | None


def _is_playlist_response(resp: Response) -> bool:
    return (
        resp.ok
        and resp.url.startswith("https://video.twimg.com/")
        and bool(_M3U8_RE.search(resp.url))
    )


def _match_recorded_playlist(
    recorded_urls: list[str], assigned_urls: set[str], poster_id: str | None
) -> str | None:
    if poster_id is None:
        return None
    return next(
        (
            url
            for url in recorded_urls
            if url not in assigned_urls and _video_id_from_url(url) == poster_id
        ),
        None,
    )


_INTERNAL_HOSTS = ("x.com", "www.x.com", "twitter.com", "www.twitter.com", "t.co")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(
        self,
        req: Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> Request | None:
        return None


def _resolve_tco_url(url: str) -> str | None:
    opener = build_opener(_NoRedirect)
    for method in ("HEAD", "GET"):
        try:
            opener.open(Request(url, method=method), timeout=10)
            return None
        except HTTPError as exc:
            if exc.code in (301, 302, 303, 307, 308):
                location = exc.headers.get("Location")
                if not location:
                    return None
                parsed = urlsplit(location)
                if (
                    parsed.scheme in ("http", "https")
                    and parsed.hostname
                    and parsed.hostname.lower() not in _INTERNAL_HOSTS
                ):
                    return location
                return None
            if exc.code == 405 and method == "HEAD":
                continue
            return None
        except URLError:
            return None
    return None


def _parse_post_url(url: str) -> tuple[str, str]:
    parsed = urlsplit(url)
    path = parsed.path.strip("/").split("/")
    if (
        parsed.scheme != "https"
        or parsed.hostname
        not in ("x.com", "www.x.com", "twitter.com", "www.twitter.com")
        or len(path) != 3
        or not path[0]
        or path[1] != "status"
        or not path[2].isdigit()
    ):
        raise ValueError("Expected an X or Twitter post URL")
    return path[0], path[2]


class X(BasePlatform):
    def __init__(self):
        self.browser = BrowserManager()
        self.session = SessionManager()
        self.platform = "x"

    def get_post_id(self, url: str) -> str:
        return _parse_post_url(url)[1]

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
                "https://x.com/i/flow/login",
                wait_until="domcontentloaded",
                timeout=30000,
            )
            print("Waiting for login...")

            try:
                async with asyncio.timeout(300):
                    while not await self.is_logged_in(context, page):
                        await asyncio.sleep(1)
            except TimeoutError as exc:
                raise TimeoutError("X login was not detected within 5 minutes") from exc
            print("Login detected")

            await self.session.save(self.platform, context)
            print("Session saved")

    async def is_logged_in(
        self, context: BrowserContext, page: Page | None = None
    ) -> bool:
        cookies = await context.cookies("https://x.com/")
        if not any(
            cookie.get("name") == "auth_token" and cookie.get("value")
            for cookie in cookies
        ):
            return False

        own_page = page is None
        if page is None:
            page = await context.new_page()
        try:
            if own_page:
                await page.goto("https://x.com/home", wait_until="domcontentloaded")
            await page.locator(
                '[data-testid="SideNav_AccountSwitcher_Button"]'
            ).wait_for(state="attached", timeout=5000 if own_page else 1000)
            return True
        except PlaywrightTimeoutError:
            return (
                page.url.split("?", 1)[0].rstrip("/") == "https://x.com/home"
                and not await page.locator('input[autocomplete="username"]').count()
            )
        finally:
            if own_page:
                await page.close()

    async def _click_for_playlist(
        self,
        page: Page,
        username: str,
        post_id: str,
        index: int,
        poster_id: str | None,
        recorded_urls: list[str],
        assigned_urls: set[str],
    ) -> str | None:
        if poster_id is None:
            candidates = [url for url in recorded_urls if url not in assigned_urls]
            if len(candidates) == 1:
                return candidates[0]

        seen_before_click = set(recorded_urls)

        def find_match() -> str | None:
            if poster_id is not None:
                return _match_recorded_playlist(
                    recorded_urls, assigned_urls, poster_id
                )
            return next(
                (
                    url
                    for url in recorded_urls
                    if url not in assigned_urls and url not in seen_before_click
                ),
                None,
            )

        clicked = False
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 15.0
        while loop.time() < deadline:
            matched = find_match()
            if matched is not None:
                return matched

            play = await page.evaluate_handle(
                _js("findPlayButton"),
                {"username": username, "postId": post_id, "index": index},
            )
            try:
                play_element = play.as_element()
                if play_element is None:
                    if not clicked:
                        return None
                else:
                    await play_element.click(force=True)
                    clicked = True
            except PlaywrightTimeoutError:
                pass
            except PlaywrightError as exc:
                if "not attached" not in str(exc):
                    raise
            finally:
                await play.dispose()

            wait_until = min(deadline, loop.time() + 1.5)
            while loop.time() < wait_until:
                matched = find_match()
                if matched is not None:
                    return matched
                await asyncio.sleep(0.25)

        return find_match()

    async def _capture_video_urls(
        self,
        page: Page,
        username: str,
        post_id: str,
        players: list[_Player],
        recorded_urls: list[str],
    ) -> list[str | None]:
        video_urls: list[str | None] = []
        assigned_urls: set[str] = set()
        for player in players:
            poster_id = _video_id_from_url(player["poster"])
            url = (
                player["src"]
                or _match_recorded_playlist(recorded_urls, assigned_urls, poster_id)
                or await self._click_for_playlist(
                    page,
                    username,
                    post_id,
                    player["index"],
                    poster_id,
                    recorded_urls,
                    assigned_urls,
                )
            )
            if url is not None:
                assigned_urls.add(url)
            video_urls.append(url)
        return video_urls

    async def fetch_with_page(self, page: Page, url: str) -> XPost:
        username, post_id = _parse_post_url(url)
        recorded_urls: list[str] = []

        def record_playlist(resp: Response) -> None:
            if _is_playlist_response(resp) and resp.url not in recorded_urls:
                recorded_urls.append(resp.url)

        page.on("response", record_playlist)
        try:
            response = await page.goto(url, wait_until="domcontentloaded")
            if response is not None and not response.ok:
                raise RuntimeError(f"X returned HTTP {response.status}")
            if "/i/flow/login" in page.url or "/login" in page.url:
                raise RuntimeError("X session expired; log in again")
            if response is not None:
                try:
                    body = (await response.text()).replace("\\/", "/")
                except PlaywrightError:
                    body = ""
                for match in _M3U8_URL_RE.findall(body):
                    if match not in recorded_urls:
                        recorded_urls.append(match)

            target_args = {"username": username, "postId": post_id}
            try:
                await page.wait_for_function(
                    _js("waitForTarget"),
                    arg=target_args,
                    timeout=10_000,
                )
            except PlaywrightTimeoutError as exc:
                raise RuntimeError("X post data was not found on the page") from exc

            players = cast(
                list[_Player] | None,
                await page.evaluate(_js("getPlayers"), target_args),
            )
            if players is None:
                raise RuntimeError("X post data was not found on the page")

            video_urls = await self._capture_video_urls(
                page, username, post_id, players, recorded_urls
            )
            post = cast(
                XPost | None,
                await page.evaluate(
                    _js("extractPost"),
                    {**target_args, "videoUrls": video_urls},
                ),
            )
            if not post:
                raise RuntimeError("X post data was not found on the page")
            short_urls = cast(
                list[str],
                await page.evaluate(_js("getCardShortUrls"), target_args),
            )
            for short_url in short_urls:
                resolved = await asyncio.to_thread(_resolve_tco_url, short_url)
                if not resolved:
                    continue
                if not post["tweet"]:
                    post["tweet"] = resolved
                elif resolved not in post["tweet"]:
                    post["tweet"] = f'{post["tweet"]}\n{resolved}'
            return post
        except PlaywrightError as exc:
            raise RuntimeError(f"Could not fetch X page: {exc}") from exc
        finally:
            page.remove_listener("response", record_playlist)

    async def fetch(self, url: str) -> XPost:
        _parse_post_url(url)

        saved_state = self.session.load(self.platform)
        if saved_state is None:
            raise RuntimeError("No saved X session; log in first")

        try:
            async with self._context(saved_state) as context:
                if not await self.is_logged_in(context):
                    raise RuntimeError("X session expired; log in again")
                page = await context.new_page()
                try:
                    return await self.fetch_with_page(page, url)
                finally:
                    await page.close()
        except PlaywrightError as exc:
            raise RuntimeError(f"Could not fetch X page: {exc}") from exc

    async def close(self) -> None:
        await self.browser.close()
        self.session.close()
