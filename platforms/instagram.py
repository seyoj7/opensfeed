from urllib.parse import urlsplit
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from platforms.base import BasePlatform, Post
from services.browser import BrowserManager
from services.auth import SessionManager


class Instagram(BasePlatform):
    def __init__(self):
        self.browser = BrowserManager()
        self.session = SessionManager()
        self.platform = "instagram"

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
        finally:
            await context.close()

    async def is_logged_in(self, context, page=None):
        own_page = page is None
        if own_page:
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

    async def fetch(self, url: str) -> Post:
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

        saved_state = self.session.load(self.platform)
        if saved_state is None:
            raise RuntimeError("No saved Instagram session; log in first")

        try:
            context = await self.browser.new_context(saved_state)
            try:
                if not await self.is_logged_in(context):
                    raise RuntimeError("Instagram session expired; log in again")
                page = await context.new_page()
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

                    post = await page.evaluate(
                        """(shortcode) => {
                        const findMedia = (value) => {
                            if (!value || typeof value !== 'object') return null;
                            if (value.code === shortcode && value.user) return value;
                            for (const child of Object.values(value)) {
                                const found = findMedia(child);
                                if (found) return found;
                            }
                            return null;
                        };
                        let media = null;
                        for (const script of document.querySelectorAll('script[type="application/json"]')) {
                            if (!script.textContent.includes(shortcode)) continue;
                            try {
                                media = findMedia(JSON.parse(script.textContent));
                                if (media) break;
                            } catch {
                                continue;
                            }
                        }
                        const article = document.querySelector('article');
                        const meta = (name) => document.querySelector(
                            `meta[property="${name}"]`
                        )?.content || null;
                        const author = article?.querySelector('header a[href^="/"]');
                        const title = meta('og:title') || '';
                        const caption = media?.caption?.text
                            || article?.querySelector('h1')?.textContent?.trim()
                            || title.match(/ on Instagram: ["“](.*)["”]$/)?.[1]
                            || null;
                        const items = media?.carousel_media?.length ? media.carousel_media : media ? [media] : [];
                        const isVideoItem = item => item.is_video || item.media_type === 2
                            || (item.video_versions || []).length > 0;
                        const isVideo = items.some(isVideoItem)
                            || !!article?.querySelector('video') || !!meta('og:video')
                            || meta('og:type') === 'video' || location.pathname.startsWith('/reel');
                        const images = items.filter(item => !isVideoItem(item))
                            .map(item => item.image_versions2?.candidates?.[0]?.url)
                            .filter(Boolean);
                        if (!images.length && !isVideo) images.push(...[...(article?.querySelectorAll('img') || [])]
                            .filter(img => !img.closest('header') && img.naturalWidth >= 200)
                            .map(img => img.currentSrc || img.src));
                        const videos = items.flatMap(item =>
                            (item.video_versions || []).map(version => version.url));
                        if (!videos.length) videos.push(...[...(article?.querySelectorAll('video, video source') || [])]
                            .map(video => video.currentSrc || video.src));
                        if (!images.length && !isVideo && meta('og:image')) images.push(meta('og:image'));
                        if (meta('og:video')) videos.push(meta('og:video'));
                        const ogPath = meta('og:url') ? new URL(meta('og:url')).pathname.split('/').filter(Boolean) : [];
                        const ogUsername = ogPath[2] === shortcode ? ogPath[0] : null;
                        return {
                            username: media?.user?.username || author?.getAttribute('href')?.split('/')[1]
                                || ogUsername || null,
                            caption,
                            image_urls: [...new Set(images.filter(url => url?.startsWith('https://')))],
                            video_urls: [...new Set(videos.filter(url => url?.startsWith('https://')))],
                            is_video: isVideo,
                            posting_date: media?.taken_at ? new Date(media.taken_at * 1000).toISOString()
                                : article?.querySelector('time[datetime]')?.dateTime
                                || meta('article:published_time') || null
                        };
                    }""",
                        path[1],
                    )
                    if not any(post.values()):
                        raise RuntimeError(
                            "Instagram post data was not found on the page"
                        )
                    return post
                finally:
                    await page.close()
            finally:
                await context.close()
        except PlaywrightError as exc:
            raise RuntimeError(f"Could not fetch Instagram page: {exc}") from exc

    async def close(self) -> None:
        await self.browser.close()
        self.session.close()
