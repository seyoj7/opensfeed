import json
import asyncio
import argparse
import sys
import config

config.HEADLESS = False
config.DEBUG_SAVE_FRAMES = True

from platforms.instagram import Instagram
from platforms.reddit import Reddit
from platforms.x import X
from services.post_processor import process_post


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("platform", choices=["ig", "x", "reddit"])
    parser.add_argument(
        "target", help="'login' or an Instagram post/Reel, X post, or Reddit post URL"
    )
    args = parser.parse_args()

    platforms: dict[str, tuple[str, type[Instagram | X | Reddit]]] = {
        "ig": ("instagram", Instagram),
        "x": ("x", X),
        "reddit": ("reddit", Reddit),
    }
    platform_name, platform_cls = platforms[args.platform]
    platform = platform_cls()

    try:
        if args.target == "login":
            await platform.login()
        else:
            post = await platform.fetch(args.target)
            record = await process_post(
                platform_name, platform.get_post_id(args.target), post
            )
            reconfigure = getattr(sys.stdout, "reconfigure", None)
            if callable(reconfigure):
                reconfigure(encoding="utf-8")
            print(json.dumps(record, indent=4, ensure_ascii=False))
    finally:
        await platform.close()


if __name__ == "__main__":
    asyncio.run(main())
