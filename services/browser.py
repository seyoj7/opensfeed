from camoucat.async_api import AsyncCamoucat
from playwright.async_api import Browser, BrowserContext, StorageState
from typing import cast
from config import HEADLESS, BROWSER_TIMEOUT, WINDOW_SIZE


class BrowserManager:

    def __init__(self):
        self.camoucat = None
        self.browser = None

    async def start(self):
        if self.browser is None:
            self.camoucat = AsyncCamoucat(
                headless=HEADLESS, i_know_what_im_doing=True, window=WINDOW_SIZE
            )
            self.browser = cast(Browser, await self.camoucat.__aenter__())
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
        if self.camoucat is not None:
            await self.camoucat.__aexit__(None, None, None)
            self.browser = None
            self.camoucat = None
