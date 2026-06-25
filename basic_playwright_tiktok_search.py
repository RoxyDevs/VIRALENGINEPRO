import asyncio

from playwright.async_api import async_playwright


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False, channel="chrome")
        page = await browser.new_page()

        await page.goto("https://www.tiktok.com", wait_until="domcontentloaded")
        await page.wait_for_timeout(1000)

        # Buscar hashtag (campo/selector puede cambiar con el tiempo)
        # Intentamos por input de búsqueda genérico.
        search_input = await page.query_selector('input[type="search"], input[placeholder*="search" i]')
        if search_input:
            await search_input.click()
            await search_input.fill("#fitness")
            await search_input.press("Enter")
        else:
            # Fallback por URL de búsqueda
            await page.goto("https://www.tiktok.com/tag/fitness", wait_until="domcontentloaded")

        await page.wait_for_timeout(3000)

        # Encuentra videos en la página y extrae views (heurística por texto)
        video_nodes = await page.query_selector_all('video')
        views_printed = set()

        for v in video_nodes:
            try:
                # Buscar texto cercano al nodo de video
                container = await v.evaluate_handle("node => node.closest('div')")
                text = ""
                if container:
                    try:
                        text = await container.evaluate("el => el.innerText")
                    except Exception:
                        text = ""

                if not text:
                    # fallback: buscar el parent y usar innerText
                    try:
                        parent = await v.evaluate_handle("node => node.parentElement")
                        if parent:
                            text = await parent.evaluate("el => el.innerText")
                    except Exception:
                        text = ""

                # Heurística: buscar el primer número con K/M/B en el texto
                import re

                m = re.search(r"(\\d+[\\d\\.,]*\\s*[KMBkmb]?)\\s*(views|view|reproducciones)?", text or "", re.I)
                if not m:
                    continue

                num = m.group(1).replace(",", "").strip().upper()
                mult = 1
                if num.endswith("K"):
                    mult = 1_000
                    num = num[:-1].strip()
                elif num.endswith("M"):
                    mult = 1_000_000
                    num = num[:-1].strip()
                elif num.endswith("B"):
                    mult = 1_000_000_000
                    num = num[:-1].strip()

                try:
                    views = int(float(num) * mult)
                except Exception:
                    continue

                if views not in views_printed:
                    views_printed.add(views)
                    print(f"views: {views:,}")
            except Exception:
                continue

        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())

