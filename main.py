import json
import asyncio
import argparse
import sys
from typing import Any, cast
import config

config.HEADLESS = False
config.DEBUG_SAVE_FRAMES = True

from platforms.config import PLATFORMS as PLATFORM_CONFIGS
from platforms.instagram import Instagram
from platforms.reddit import Reddit
from platforms.threads import Threads
from platforms.x import X
from services.post_processor import process_post


async def main() -> None:
    platform_classes: dict[str, type[Instagram | X | Reddit | Threads]] = {
        "x": X,
        "instagram": Instagram,
        "reddit": Reddit,
        "threads": Threads,
    }
    cli_aliases = {"ig": "instagram"}

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "platform", choices=list(PLATFORM_CONFIGS) + list(cli_aliases)
    )
    parser.add_argument(
        "target",
        help="'login' or an Instagram post/Reel, X post, Reddit post, or Threads post URL",
    )
    args = parser.parse_args()

    arg_platform: str = args.platform
    platform_name = cli_aliases.get(arg_platform, arg_platform)
    platform_cfg = PLATFORM_CONFIGS[platform_name]
    platform = platform_classes[platform_cfg.name]()

    try:
        if args.target == "login":
            await platform.login()
        else:
            post = await platform.fetch(args.target)
            post_id: str = cast(dict[str, Any], post).get(
                "post_id"
            ) or platform.get_post_id(args.target)
            record = await process_post(platform_name, post_id, post)
            reconfigure = getattr(sys.stdout, "reconfigure", None)
            if callable(reconfigure):
                reconfigure(encoding="utf-8")
            print(json.dumps(record, indent=4, ensure_ascii=False))
    finally:
        await platform.close()


if __name__ == "__main__":
    asyncio.run(main())
