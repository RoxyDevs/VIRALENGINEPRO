import asyncio

from playwright.async_api import async_playwright


async def extract_title(url: str) -> str:
    browser = None
    page = None
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            page = await browser.new_page()

            await page.goto(url, wait_until="domcontentloaded")
            await page.wait_for_timeout(500)

            title = await page.title()
            return title
    except Exception as e:
        return f"ERROR: {e}"
    finally:
        try:
            if page:
                await page.close()
        except Exception:
            pass
        try:
            if browser:
                await browser.close()
        except Exception:
            pass


async def main():
    url = "https://www.tiktok.com"
    title = await extract_title(url)
    print(title)


if __name__ == "__main__":
    asyncio.run(main())

