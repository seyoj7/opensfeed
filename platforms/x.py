import asyncio
import re
from urllib.parse import urlsplit
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from platforms.base import BasePlatform, Post
from services.browser import BrowserManager
from services.auth import SessionManager


class X(BasePlatform):
    def __init__(self):
        self.browser = BrowserManager()
        self.session = SessionManager()
        self.platform = "x"

    async def login(self) -> None:
        saved_state = self.session.load(self.platform)
        context = await self.browser.new_context(saved_state)

        try:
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
        finally:
            await context.close()

    async def is_logged_in(self, context, page=None):
        cookies = await context.cookies("https://x.com/")
        if not any(
            cookie["name"] == "auth_token" and cookie["value"] for cookie in cookies
        ):
            return False

        own_page = page is None
        if own_page:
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

    async def fetch(self, url: str) -> Post:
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

        saved_state = self.session.load(self.platform)
        if saved_state is None:
            raise RuntimeError("No saved X session; log in first")

        try:
            context = await self.browser.new_context(saved_state)
            try:
                if not await self.is_logged_in(context):
                    raise RuntimeError("X session expired; log in again")
                page = await context.new_page()
                try:
                    response = await page.goto(url, wait_until="domcontentloaded")
                    if response is not None and not response.ok:
                        raise RuntimeError(f"X returned HTTP {response.status}")
                    if "/i/flow/login" in page.url or "/login" in page.url:
                        raise RuntimeError("X session expired; log in again")
                    try:
                        await page.locator(
                            f'a[href*="/status/{path[2]}"]'
                        ).first.wait_for(state="attached", timeout=10_000)
                    except PlaywrightTimeoutError:
                        pass

                    video_url = None
                    image_meta = page.locator('meta[property="og:image"]').first
                    image_url = (
                        await image_meta.get_attribute("content")
                        if await image_meta.count()
                        else None
                    )
                    if image_url:
                        image_path = urlsplit(image_url).path
                        video = page.locator(f'video[poster*="{image_path}"]').first
                        if await video.count() and not (
                            await video.evaluate(
                                "video => video.currentSrc || video.src"
                            )
                        ).startswith("https://"):
                            play = page.locator(
                                'div[role="group"][aria-label="Video"]'
                                f':has(video[poster*="{image_path}"]) '
                                'button[data-slot="xds-button"][aria-label="Play"]'
                            ).first
                            if await play.count():
                                try:
                                    async with page.expect_response(
                                        lambda response: response.ok
                                        and response.url.startswith(
                                            "https://video.twimg.com/"
                                        )
                                        and bool(
                                            re.search(
                                                r"/pl/[^/]+\.m3u8(?:\?|$)", response.url
                                            )
                                        ),
                                        timeout=15_000,
                                    ) as video_response:
                                        await play.click()
                                    video_url = (await video_response.value).url
                                except PlaywrightTimeoutError:
                                    pass

                    post = await page.evaluate(
                        r"""({postId, videoUrl}) => {
                        const meta = (name) => document.querySelector(
                            `meta[property="${name}"], meta[name="${name}"]`
                        )?.content || null;
                        const link = document.querySelector(`a[href*="/status/${postId}"]`);
                        const article = link?.closest('[data-testid="tweet"]');
                        const postVideos = [...(article?.querySelectorAll('video') || [])];
                        const imagePath = meta('og:image') ? new URL(meta('og:image')).pathname : null;
                        const targetVideo = imagePath && [...document.querySelectorAll('video')]
                            .find(video => video.poster && new URL(video.poster).pathname === imagePath);
                        const isVideo = postVideos.length > 0 || !!article?.querySelector('[data-testid="videoPlayer"]')
                            || !!targetVideo || !!meta('og:video') || meta('twitter:card') === 'player';
                        const posters = new Set(postVideos.filter(video => video.poster)
                            .map(video => new URL(video.poster).pathname));
                        if (targetVideo) posters.add(new URL(targetVideo.poster).pathname);
                        const images = [...(article?.querySelectorAll('img[src*="pbs.twimg.com/media/"]') || [])]
                            .map(image => image.currentSrc || image.src)
                            .filter(url => !posters.has(new URL(url).pathname));
                        if (!images.length && !isVideo && meta('og:image')) images.push(meta('og:image'));
                        const videos = [...(article?.querySelectorAll('video, video source') || [])]
                            .map(video => video.currentSrc || video.src);
                        if (targetVideo) videos.push(targetVideo.currentSrc || targetVideo.src);
                        if (meta('og:video')) videos.push(meta('og:video'));
                        if (videoUrl) videos.push(videoUrl);
                        return {
                            username: meta('twitter:creator')?.replace(/^@/, '')
                                || meta('article:author')?.split('/').filter(Boolean).at(-1) || null,
                            caption: article?.querySelector('[data-testid="tweetText"]')?.textContent?.trim()
                                || meta('og:description') || null,
                            image_urls: [...new Set(images.filter(url => url?.startsWith('https://')))],
                            video_urls: [...new Set(videos.filter(url => url?.startsWith('https://')))],
                            is_video: isVideo,
                            posting_date: article?.querySelector('time[datetime]')?.dateTime
                                || meta('article:published_time') || null
                        };
                    }""",
                        {"postId": path[2], "videoUrl": video_url},
                    )
                    if not any(post.values()):
                        raise RuntimeError("X post data was not found on the page")
                    return post
                finally:
                    await page.close()
            finally:
                await context.close()
        except PlaywrightError as exc:
            raise RuntimeError(f"Could not fetch X page: {exc}") from exc

    async def close(self) -> None:
        await self.browser.close()
        self.session.close()
