import asyncio
import re
import subprocess
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TypedDict, cast
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4

from playwright.async_api import BrowserContext, Page, Response, StorageState
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from config import VIDEO_DIR
from services.auth import SessionManager
from services.browser import BrowserManager
from services.downloader import ffmpeg

USER_AGENT = "linux:opensfeed:1.0 (local research tool)"
_REDDIT_HOSTS = ("reddit.com", "www.reddit.com", "old.reddit.com", "new.reddit.com")
_QUALITY_RE = re.compile(r"(?:DASH|CMAF|HLS)_(\d+)", re.IGNORECASE)
_DOM_JS = Path(__file__).with_name("reddit_dom.js").read_text(encoding="utf-8")


def _js(fn_name: str) -> str:
    return f"() => {{\n{_DOM_JS}\nreturn {fn_name}();\n}}"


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


class _ExtractedResult(TypedDict):
    post: RedditPost
    video_is_gif: bool


def _validate_reddit_url(url: str) -> tuple[str, str]:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or host not in _REDDIT_HOSTS:
        raise ValueError("Expected a Reddit post URL on reddit.com")
    return host, parsed.path


def _post_id_from_path(path: str) -> str:
    parts = path.strip("/").split("/")
    if "comments" not in parts:
        raise ValueError("Expected a Reddit post URL containing /comments/<id>")
    idx = parts.index("comments")
    if idx + 1 >= len(parts) or not re.fullmatch(r"[A-Za-z0-9_-]+", parts[idx + 1]):
        raise ValueError("Expected a valid Reddit post ID in the URL")
    return parts[idx + 1]


def _video_quality_key(url: str) -> tuple[int, int]:
    path = urlsplit(url).path
    match = _QUALITY_RE.search(path)
    if match:
        return (1, int(match.group(1)))
    if path.lower().endswith(".m3u8"):
        return (2, 0)
    return (0, 0)


def _audio_candidates_for_video(video_url: str) -> list[str]:
    parsed = urlsplit(video_url)
    if (parsed.hostname or "").lower() != "v.redd.it":
        return []
    if parsed.path.lower().endswith(".m3u8"):
        return []
    base = video_url.split("?", 1)[0].rsplit("/", 1)[0]
    return [
        f"{base}/DASH_AUDIO_128.mp4",
        f"{base}/DASH_AUDIO_64.mp4",
        f"{base}/audio",
    ]


def _download_to(url: str, target: Path) -> bool:
    req = Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urlopen(req, timeout=30) as resp, target.open("wb") as out:
            while chunk := resp.read(65536):
                out.write(chunk)
        return target.is_file() and target.stat().st_size > 0
    except HTTPError:
        target.unlink(missing_ok=True)
        return False


def _mux_video_and_audio(
    post_id: str, video_url: str, audio_candidates: list[str], index: int = 1
) -> Path:
    VIDEO_DIR.mkdir(parents=True, exist_ok=True)
    output_path = VIDEO_DIR / f"reddit_{post_id}_{index}.mp4"
    if output_path.is_file() and output_path.stat().st_size > 0:
        return output_path

    token = uuid4().hex
    video_tmp = VIDEO_DIR / f"reddit_{post_id}_{index}.{token}.video.part.mp4"
    audio_tmp = VIDEO_DIR / f"reddit_{post_id}_{index}.{token}.audio.part.mp4"
    out_tmp = VIDEO_DIR / f"reddit_{post_id}_{index}.{token}.mux.part.mp4"
    try:
        if not _download_to(video_url, video_tmp):
            raise RuntimeError(f"Could not download Reddit video from {video_url}")

        has_audio = False
        for audio_url in audio_candidates:
            if _download_to(audio_url, audio_tmp):
                has_audio = True
                break

        if has_audio:
            result = subprocess.run(
                [
                    str(ffmpeg()),
                    "-nostdin",
                    "-loglevel",
                    "error",
                    "-i",
                    str(video_tmp),
                    "-i",
                    str(audio_tmp),
                    "-c",
                    "copy",
                    "-shortest",
                    str(out_tmp),
                ],
                check=False,
                capture_output=True,
                text=True,
            )
            if result.returncode != 0:
                detail = result.stderr.strip() or "ffmpeg failed"
                raise RuntimeError(f"Could not merge Reddit video and audio: {detail}")
            out_tmp.replace(output_path)
        else:
            video_tmp.replace(output_path)
        return output_path
    finally:
        video_tmp.unlink(missing_ok=True)
        audio_tmp.unlink(missing_ok=True)
        out_tmp.unlink(missing_ok=True)


def get_post_id(url: str) -> str:
    _, path = _validate_reddit_url(url)
    return _post_id_from_path(path)


class Reddit:
    def __init__(self):
        self.browser = BrowserManager()
        self.session = SessionManager()
        self.platform = "reddit"
        self._last_post_id: str | None = None

    def get_post_id(self, url: str) -> str:
        _, path = _validate_reddit_url(url)
        if "/s/" in path and self._last_post_id is not None:
            return self._last_post_id
        return _post_id_from_path(path)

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
                "https://www.reddit.com/login/",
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
                    "Reddit login was not detected within 5 minutes"
                ) from exc
            print("Login detected")

            await self.session.save(self.platform, context)
            print("Session saved")

    async def is_logged_in(
        self, context: BrowserContext, page: Page | None = None
    ) -> bool:
        cookies = await context.cookies("https://www.reddit.com/")
        if not any(
            cookie.get("name") == "reddit_session" and cookie.get("value")
            for cookie in cookies
        ):
            return False

        own_page = page is None
        if page is None:
            page = await context.new_page()
        try:
            if own_page:
                await page.goto(
                    "https://www.reddit.com/", wait_until="domcontentloaded"
                )
            await page.locator("#expand-user-drawer-button").wait_for(
                state="attached", timeout=5000 if own_page else 1000
            )
            return True
        except PlaywrightTimeoutError:
            return not await page.locator("#login-button").count()
        finally:
            if own_page:
                await page.close()

    async def fetch_with_page(self, page: Page, url: str) -> RedditPost:
        _, path = _validate_reddit_url(url)
        if "/s/" not in path:
            _post_id_from_path(path)

        recorded_video_urls: list[str] = []

        def record_media(resp: Response) -> None:
            if (
                resp.ok
                and resp.url.startswith("https://v.redd.it/")
                and (".m3u8" in resp.url or "DASH_" in resp.url)
                and "AUDIO" not in resp.url.upper()
                and resp.url not in recorded_video_urls
            ):
                recorded_video_urls.append(resp.url)

        page.on("response", record_media)
        try:
            response = await page.goto(
                url, wait_until="domcontentloaded", timeout=30_000
            )
            if response is not None and response.status == 429:
                raise RuntimeError(
                    "Reddit rate limited the request (HTTP 429); try again later"
                )
            if response is not None and response.status == 403:
                raise RuntimeError("Reddit blocked the request (HTTP 403)")
            if response is not None and not response.ok:
                raise RuntimeError(f"Reddit returned HTTP {response.status}")

            _, final_path = _validate_reddit_url(page.url)
            if "/s/" in final_path:
                raise RuntimeError("Reddit share link did not redirect to a post")
            post_id = _post_id_from_path(final_path)
            self._last_post_id = post_id

            try:
                await page.locator("shreddit-post").first.wait_for(
                    state="attached", timeout=10_000
                )
            except PlaywrightTimeoutError as exc:
                raise RuntimeError("Reddit post data was not found on the page") from exc

            try:
                await page.locator('shreddit-comment[depth="0"]').first.wait_for(
                    state="attached", timeout=5_000
                )
            except PlaywrightTimeoutError:
                pass

            extracted = cast(
                _ExtractedResult | None,
                await page.evaluate(_js("extractPost")),
            )
            if not extracted:
                raise RuntimeError("Reddit post data was not found on the page")

            post = extracted["post"]
            candidates = [u for u in post["video_urls"] if u] + recorded_video_urls
            if candidates:
                post["video_urls"] = [max(candidates, key=_video_quality_key)]
                post["is_video"] = True

            video_url = post["video_urls"][0] if post["video_urls"] else None
            if video_url and not extracted["video_is_gif"]:
                audio_candidates = _audio_candidates_for_video(video_url)
                if audio_candidates:
                    await asyncio.to_thread(
                        _mux_video_and_audio, post_id, video_url, audio_candidates, 1
                    )
            return post
        except PlaywrightError as exc:
            raise RuntimeError(f"Could not fetch Reddit page: {exc}") from exc
        finally:
            page.remove_listener("response", record_media)

    async def fetch(self, url: str) -> RedditPost:
        _, path = _validate_reddit_url(url)
        if "/s/" not in path:
            _post_id_from_path(path)

        saved_state = self.session.load(self.platform)
        if saved_state is None:
            raise RuntimeError("No saved Reddit session; log in first")

        try:
            async with self._context(saved_state) as context:
                if not await self.is_logged_in(context):
                    raise RuntimeError("Reddit session expired; log in again")
                page = await context.new_page()
                try:
                    return await self.fetch_with_page(page, url)
                finally:
                    await page.close()
        except PlaywrightError as exc:
            raise RuntimeError(f"Could not fetch Reddit page: {exc}") from exc

    async def close(self) -> None:
        await self.browser.close()
        self.session.close()
