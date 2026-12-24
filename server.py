import logging
import sys
from typing import Literal

from mcp.server.fastmcp import FastMCP

from platforms.instagram import Instagram
from platforms.x import X
from services.post_processor import process_post

logging.basicConfig(level=logging.INFO, stream=sys.stderr)
logging.getLogger("mcp").setLevel(logging.WARNING)
logger = logging.getLogger("opensfeed")

mcp = FastMCP("opensfeed", host="127.0.0.1", port=8000, streamable_http_path="/mcp")

PLATFORMS = {
    "instagram": Instagram,
    "x": X,
}


@mcp.tool()
async def fetch_post(platform: Literal["instagram", "x"], url: str) -> dict:
    """Fetch an Instagram post or Reel, or an X post, by its URL."""
    
    logger.info("fetch_post request: platform=%s url=%s", platform, url)
    client = PLATFORMS[platform]()
    try:
        post = await client.fetch(url)
        result = await process_post(platform, url, post)
    except Exception:
        logger.exception("fetch_post failed: platform=%s url=%s", platform, url)
        raise
    finally:
        await client.close()
    logger.info("fetch_post succeeded: platform=%s url=%s", platform, url)
    return result


if __name__ == "__main__":
    print("Opensfeed MCP server running at http://127.0.0.1:8000/mcp", file=sys.stderr)
    mcp.run(transport="streamable-http")
