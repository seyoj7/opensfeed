from camoufox.async_api import AsyncCamoufox
from playwright.async_api import Browser, BrowserContext, StorageState
from typing import cast
from config import HEADLESS, BROWSER_TIMEOUT


class BrowserManager:

    def __init__(self):
        self.camoufox = None
        self.browser = None

    async def start(self):
        if self.browser is None:
            self.camoufox = AsyncCamoufox(
                headless=HEADLESS, i_know_what_im_doing=True, window=(1280, 720)
            )
            self.browser = cast(Browser, await self.camoufox.__aenter__())
        return self.browser

    async def new_context(
        self, storage_state: StorageState | None = None
    ) -> BrowserContext:
        browser = await self.start()

        context = await browser.new_context(storage_state=storage_state)

        context.set_default_timeout(BROWSER_TIMEOUT)
        print("Context created")
        return context

    async def close(self):
        if self.camoufox is not None:
            await self.camoufox.__aexit__(None, None, None)
            self.browser = None
            self.camoufox = None
