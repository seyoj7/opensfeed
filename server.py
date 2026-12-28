import asyncio
import base64
import json
import logging
import sys
from typing import Any

from mcp import types
from mcp.server.fastmcp import FastMCP
from playwright.async_api import BrowserContext, Page, StorageState

from config import ENABLED_PLATFORMS
from platforms.instagram import Instagram
from platforms.reddit import Reddit
from platforms.x import X
from services.auth import SessionManager
from services.browser import BrowserManager
from services.frames import Frame
from services.post_processor import process_post_with_frames

logging.basicConfig(level=logging.INFO, stream=sys.stderr)
logging.getLogger("mcp").setLevel(logging.WARNING)
logging.getLogger("mcp.server.streamable_http").setLevel(logging.CRITICAL)
logger = logging.getLogger("opensfeed")

mcp = FastMCP("opensfeed", host="127.0.0.1", port=8000, streamable_http_path="/mcp")

PLATFORMS: dict[str, type[Instagram | X | Reddit]] = {
    "instagram": Instagram,
    "x": X,
    "reddit": Reddit,
}

STARTUP_PLATFORMS = {
    "instagram": ("https://www.instagram.com/", "python main.py ig login"),
    "x": ("https://x.com/home", "python main.py x login"),
    "reddit": ("https://www.reddit.com/", "python main.py reddit login"),
}

browser_manager: BrowserManager | None = None
browser_context: BrowserContext | None = None
tabs: dict[str, Page] = {}
tab_locks: dict[str, asyncio.Lock] = {
    platform: asyncio.Lock() for platform in PLATFORMS
}


async def startup() -> None:
    global browser_manager, browser_context

    sessions = SessionManager()
    try:
        states: dict[str, StorageState] = {}
        for platform in ENABLED_PLATFORMS:
            _, login_cmd = STARTUP_PLATFORMS[platform]
            state = sessions.load(platform)
            if state is None:
                logger.warning(
                    "No saved %s session; please log in with `%s`",
                    platform,
                    login_cmd,
                )
            else:
                states[platform] = state
    finally:
        sessions.close()

    if not states:
        return

    browser_manager = BrowserManager()
    storage_state: StorageState = {
        "cookies": [c for state in states.values() for c in state.get("cookies", [])],
        "origins": [o for state in states.values() for o in state.get("origins", [])],
    }
    browser_context = await browser_manager.new_context(storage_state=storage_state)
    first_page: Page | None = None
    for platform in states:
        if first_page is None:
            page = await browser_context.new_page()
            first_page = page
        else:
            async with browser_context.expect_page() as page_info:
                await first_page.evaluate(
                    "window.open('about:blank', '_blank', 'noopener')"
                )
            page = await page_info.value
        tabs[platform] = page

    for platform, page in tabs.items():
        home_url = STARTUP_PLATFORMS[platform][0]
        await page.goto(home_url, wait_until="domcontentloaded")
        logger.info("Opened %s tab at %s", platform, home_url)


async def shutdown() -> None:
    global browser_manager, browser_context
    tabs.clear()
    try:
        if browser_context is not None:
            await browser_context.close()
    finally:
        browser_context = None
        if browser_manager is not None:
            await browser_manager.close()
            browser_manager = None


def _build_tool_result(
    result: dict[str, Any], frames_by_video: list[list[Frame]]
) -> list[types.TextContent | types.ImageContent]:
    payload = result.copy()
    payload.pop("local_video_paths", None)
    payload.pop("local_image_paths", None)
    content: list[types.TextContent | types.ImageContent] = [
        types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))
    ]
    for video_index, video_frames in enumerate(frames_by_video, 1):
        for frame in video_frames:
            content.append(
                types.TextContent(
                    type="text",
                    text=f"Video {video_index} frame at {frame['timestamp']:.2f}s",
                )
            )
            content.append(
                types.ImageContent(
                    type="image",
                    data=base64.b64encode(frame["data"]).decode("ascii"),
                    mimeType="image/jpeg",
                )
            )
    return content


async def _fetch_post(
    platform: str, url: str
) -> list[types.TextContent | types.ImageContent]:
    tool = f"fetch_{platform}_post"
    logger.info("%s request: platform=%s url=%s", tool, platform, url)
    if platform not in ENABLED_PLATFORMS:
        error = RuntimeError(f"Platform '{platform}' is not enabled")
        logger.error("%s failed: platform=%s url=%s (%s)", tool, platform, url, error)
        raise error
    page = tabs.get(platform)
    if page is None:
        login_cmd = STARTUP_PLATFORMS[platform][1]
        error = RuntimeError(
            f"No {platform} tab available; please log in with `{login_cmd}`"
        )
        logger.error("%s failed: platform=%s url=%s (%s)", tool, platform, url, error)
        raise error
    client = PLATFORMS[platform]()
    try:
        async with tab_locks[platform]:
            post = await client.fetch_with_page(page, url)
        result, frames_by_video = await process_post_with_frames(
            platform, client.get_post_id(url), post
        )
    except Exception:
        logger.exception("%s failed: platform=%s url=%s", tool, platform, url)
        raise
    finally:
        await client.close()
    logger.info("%s succeeded: platform=%s url=%s", tool, platform, url)
    return _build_tool_result(result, frames_by_video)


@mcp.tool(structured_output=False)
async def fetch_x_post(
    url: str,
) -> list[types.TextContent | types.ImageContent]:
    """Fetch an X (Twitter) post from its link. Returns the tweet text, quoted tweet, images, video frames and transcripts."""
    return await _fetch_post("x", url)


@mcp.tool(structured_output=False)
async def fetch_instagram_post(
    url: str,
) -> list[types.TextContent | types.ImageContent]:
    """Fetch an Instagram post or reel from its link. Returns the caption, images, video frames and transcripts."""
    return await _fetch_post("instagram", url)


@mcp.tool(structured_output=False)
async def fetch_reddit_post(
    url: str,
) -> list[types.TextContent | types.ImageContent]:
    """Fetch a Reddit post from its link. Returns the title, text, subreddit, score, top comments, images, video frames and transcripts."""
    return await _fetch_post("reddit", url)


async def main() -> None:
    try:
        await startup()
        if not tabs:
            return
        print(
            "Opensfeed MCP server running at http://127.0.0.1:8000/mcp", file=sys.stderr
        )
        await mcp.run_streamable_http_async()
    finally:
        await shutdown()


if __name__ == "__main__":
    asyncio.run(main())
