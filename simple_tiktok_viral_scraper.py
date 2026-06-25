import asyncio
import json
import random
import re
from datetime import datetime
from typing import List, Dict, Optional

from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError


def _parse_number(text: str) -> int:
    text = (text or "").strip().upper().replace(",", "")
    if not text:
        return 0
    multipliers = {"K": 1e3, "M": 1e6, "B": 1e9}
    for suffix, mult in multipliers.items():
        if suffix in text:
            try:
                val = float(text.replace(suffix, ""))
                return int(val * mult)
            except Exception:
                return 0
    digits = re.sub(r"[^\d]", "", text)
    return int(digits) if digits else 0


def _extract_hashtags(text: str) -> List[str]:
    return re.findall(r"#(\w+)", text or "")


async def scrape_tiktok_videos(
    query: str,
    limit: int = 10,
    output_path: str = "tiktok_viral_videos.json",
    headless: bool = True,
    min_delay: float = 1.5,
    max_delay: float = 3.5,
) -> List[Dict]:
    browser = None
    context = None
    page = None

    results: List[Dict] = []

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=headless)
            context = await browser.new_context(
                viewport={"width": 1080, "height": 1920},
                user_agent=(
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                ),
                locale="es-ES",
            )
            page = await context.new_page()

            # TikTok web search (puede variar por layout/DOM)
            # Usamos /search?q=... como entrada
            await page.goto(f"https://www.tiktok.com/search?q={query}", wait_until="domcontentloaded")
            await page.wait_for_load_state("networkidle")
            await asyncio.sleep(random.uniform(min_delay, max_delay))

            # Scroll para cargar más resultados
            last_height = 0
            safety = 0
            while len(results) < limit and safety < 10:
                safety += 1

                # Intentar extraer tarjetas/video links
                # (Selectores genéricos; si TikTok cambia, ajustar selectores)
                cards = await page.query_selector_all('a[href*="/video/"]')
                seen_urls = {r.get("url") for r in results}

                for card in cards:
                    if len(results) >= limit:
                        break

                    href = await card.get_attribute("href")
                    if not href:
                        continue

                    url = href
                    if url.startswith("/"):
                        url = f"https://www.tiktok.com{url}"
                    if url in seen_urls:
                        continue

                    # Intentar encontrar contenedor cercano para extraer texto (views/desc)
                    # Nota: esto es heurístico.
                    parent_text = ""
                    try:
                        parent = await card.evaluate_handle("node => node.parentElement")
                        if parent:
                            parent_text = await parent.json_value()
                    except Exception:
                        parent_text = ""

                    # Intentar obtener texto desde el elemento card
                    try:
                        card_text = (await card.inner_text()).strip()
                    except Exception:
                        card_text = ""

                    combined_text = f"{card_text} {parent_text}".strip()
                    hashtags = _extract_hashtags(combined_text)

                    # Views: heurística por cercanía a patrones como "views" o números cortos
                    views = 0
                    try:
                        # Buscar el primer número grande/compacto en el texto
                        m = re.search(r"(\d+[\d\.,]*\s*[KMBkmb]?)\s*(views|view|reproducciones)?", combined_text, re.I)
                        if m:
                            views = _parse_number(m.group(1))
                    except Exception:
                        views = 0

                    # Descripción: heurística (primeros ~140 chars sin hashtags)
                    description = combined_text
                    # Reducir ruido eliminando enlaces/hashtags
                    description = re.sub(r"https?://\S+", "", description)
                    description = re.sub(r"#\w+", "", description)
                    description = re.sub(r"\s+", " ", description).strip()
                    if len(description) > 0:
                        description = description[:140]

                    results.append(
                        {
                            "url": url,
                            "views": views,
                            "description": description,
                            "hashtags": hashtags,
                            "scraped_at": datetime.utcnow().isoformat() + "Z",
                            "query": query,
                        }
                    )
                    seen_urls.add(url)

                # Scroll
                try:
                    height = await page.evaluate("() => document.body.scrollHeight")
                    if height == last_height:
                        safety += 1
                    last_height = height
                    await page.evaluate("() => window.scrollBy(0, document.body.scrollHeight)")
                    await asyncio.sleep(random.uniform(min_delay, max_delay))
                except PlaywrightTimeoutError:
                    break

            # Guardado
            payload = {
                "metadata": {
                    "query": query,
                    "limit": limit,
                    "count": len(results),
                    "headless": headless,
                    "generated_at": datetime.utcnow().isoformat() + "Z",
                },
                "videos": results,
            }

            with open(output_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)

            return results

    except Exception as e:
        # Guardar lo que se tenga
        payload = {
            "metadata": {
                "query": query,
                "limit": limit,
                "count": len(results),
                "headless": headless,
                "generated_at": datetime.utcnow().isoformat() + "Z",
                "error": str(e),
            },
            "videos": results,
        }
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        return results

    finally:
        try:
            if page:
                await page.close()
        except Exception:
            pass
        try:
            if context:
                await context.close()
        except Exception:
            pass
        try:
            if browser:
                await browser.close()
        except Exception:
            pass


async def main():
    query = "#desarrollopersonal"
    limit = 10
    output_path = "tiktok_viral_videos.json"
    headless = True

    await scrape_tiktok_videos(
        query=query,
        limit=limit,
        output_path=output_path,
        headless=headless,
    )


if __name__ == "__main__":
    asyncio.run(main())

