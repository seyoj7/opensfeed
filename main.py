import json
import asyncio
import argparse
import sys
from platforms.base import BasePlatform
from platforms.instagram import Instagram
from platforms.x import X
from services.post_processor import process_post


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("platform", choices=["ig", "x"])
    parser.add_argument("url", nargs="?", help="Instagram post/Reel or X post URL")
    args = parser.parse_args()

    platforms: dict[str, tuple[str, type[BasePlatform]]] = {
        "ig": ("instagram", Instagram),
        "x": ("x", X),
    }
    platform_name, platform_cls = platforms[args.platform]
    platform = platform_cls()

    try:
        if args.url:
            post = await platform.fetch(args.url)
            record = await process_post(platform_name, args.url, post)
            reconfigure = getattr(sys.stdout, "reconfigure", None)
            if callable(reconfigure):
                reconfigure(encoding="utf-8")
            print(json.dumps(record, indent=4, ensure_ascii=False))
        else:
            await platform.login()
    finally:
        await platform.close()


if __name__ == "__main__":
    asyncio.run(main())
