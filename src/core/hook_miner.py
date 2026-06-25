# Scraper y analizador de hooks virales (TikTok) — Playwright + SQLite + JSON/CSV
# Nota: el scraping de sitios puede cambiar con frecuencia y puede estar sujeto a términos de uso.
# Este código está pensado para investigación/QA de contenido y requiere revisar selectores.

import argparse
import os
import asyncio
import csv
import json
import logging
import random
import re
import sqlite3
import sys
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError


# -----------------------------
# Utilidades
# -----------------------------

def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_number(text: str) -> int:
    """Convierte texto tipo '1.2M' o '50K' a número."""
    if not text:
        return 0

    t = text.strip().upper().replace(',', '')
    multipliers = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}

    for suffix, mult in multipliers.items():
        if suffix in t:
            num = re.sub(r"[^\d\.]", "", t.replace(suffix, ""))
            if not num or num == ".":
                return 0
            return int(float(num) * mult)

    digits = re.sub(r"[^\d]", "", t)
    return int(digits) if digits else 0


def clean_text(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip()


def extract_hashtags(text: str) -> List[str]:
    return re.findall(r"#(\w+)", text or "")


def classify_hook(text: str) -> str:
    """Clasifica el hook en categorías basadas en palabras/semántica aproximada."""
    t = (text or "").lower()

    patterns = {
        "question": ["¿sabías", "por qué", "cómo", "cuál", "?"],
        "story": ["nunca olvidé", "el día que", "historia", "cuando", "antes de"],
        "controversy": ["estoy cansado", "odio", "la verdad sobre", "nunca hagas", "lo peor"],
        "fomo": ["última oportunidad", "antes de que", "urgente", "no lo dejes para después", "ultimo"],
        "social_proof": ["millones", "todo el mundo", "viral", "la gente", "personas"],
        "curiosity_gap": ["esto es lo que", "lo que no te cuentan", "realmente", "la verdad sobre"],
        "transformation": ["antes y después", "cambié", "pasé de", "ahora", "transformé"],
    }

    # reglas priorizadas por señales más específicas
    prioritized = [
        ("transformation", patterns["transformation"]),
        ("question", patterns["question"]),
        ("story", patterns["story"]),
        ("controversy", patterns["controversy"]),
        ("fomo", patterns["fomo"]),
        ("social_proof", patterns["social_proof"]),
        ("curiosity_gap", patterns["curiosity_gap"]),
    ]

    for hook_type, keywords in prioritized:
        if any(k in t for k in keywords):
            return hook_type

    return "other"


# -----------------------------
# Modelos / DB
# -----------------------------

@dataclass
class HookRecord:
    url: str
    views_text_raw: str
    views: int
    likes: int
    description: str
    hashtags: str  # guardamos como string serializado para SQL
    audio_name: str
    username: str
    published_date: str
    hook_text: str
    hook_type: str
    niche: str
    created_at: str

    @property
    def hashtags_list(self) -> List[str]:
        try:
            data = json.loads(self.hashtags)
            if isinstance(data, list):
                return [str(x) for x in data]
        except Exception:
            pass
        return []


def init_db(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS hooks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            url TEXT NOT NULL,
            views_text_raw TEXT,
            views INTEGER,
            likes INTEGER,
            description TEXT,
            hashtags TEXT,
            audio_name TEXT,
            username TEXT,
            published_date TEXT,
            hook_text TEXT,
            hook_type TEXT,
            niche TEXT,
            created_at TEXT
        );
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_hooks_niche ON hooks(niche);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_hooks_url ON hooks(url);")
    conn.commit()
    return conn


def insert_records(conn: sqlite3.Connection, records: List[HookRecord]) -> None:
    if not records:
        return

    payload = [
        (
            r.url,
            r.views_text_raw,
            r.views,
            r.likes,
            r.description,
            r.hashtags,
            r.audio_name,
            r.username,
            r.published_date,
            r.hook_text,
            r.hook_type,
            r.niche,
            r.created_at,
        )
        for r in records
    ]

    conn.executemany(
        """
        INSERT INTO hooks(
            url, views_text_raw, views, likes, description, hashtags,
            audio_name, username, published_date, hook_text, hook_type,
            niche, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
        """,
        payload,
    )
    conn.commit()


# -----------------------------
# Scraper
# -----------------------------

USER_AGENTS = [
    # Lista corta inicial (10 UA). Ajusta/expande si necesitas.
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 13_6) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.2 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:123.0) Gecko/20100101 Firefox/123.0",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_3 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
    "Mozilla/5.0 (Android 14; Mobile; rv:124.0) Gecko/124.0 Firefox/124.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Edg/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Linux; Android 13; SM-G991B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36",
]


async def random_delay(a: float, b: float) -> None:
    await asyncio.sleep(random.uniform(a, b))


async def safe_text(el) -> str:
    try:
        return clean_text(await el.inner_text())
    except Exception:
        return ""


async def safe_attr(el, attr: str) -> str:
    try:
        v = await el.get_attribute(attr)
        return v or ""
    except Exception:
        return ""


class TikTokHookScraper:
    def __init__(
        self,
        niche: str,
        limit: int,
        min_views: int = 0,
        config_path: Optional[Path] = None,
        headless: bool = True,
        proxy: Optional[Dict[str, str]] = None,
    ):
        self.niche = niche
        self.limit = limit
        self.min_views = min_views
        self.headless = headless
        self.proxy = proxy

        # rutas (por convención, dentro de repo)
        base_dir = Path(__file__).resolve().parents[2]  # .../src/core -> repo root
        self.data_dir = base_dir / "data"
        self.json_dir = self.data_dir / "hooks"
        self.json_dir.mkdir(parents=True, exist_ok=True)
        self.sqlite_path = self.data_dir / "viral_engine.db"

        self.conn = init_db(self.sqlite_path)

        # salida
        self._records: List[HookRecord] = []
        self._seen_urls = set()

        self.config_path = config_path

    async def scrape(self) -> Tuple[List[HookRecord], Dict[str, Any]]:
        stats = {
            "niche": self.niche,
            "limit": self.limit,
            "min_views": self.min_views,
            "scraped": 0,
            "inserted": 0,
            "started_at": utc_now_iso(),
            "ended_at": None,
        }

        async with async_playwright() as p:
            chromium = p.chromium
            # Más sigiloso / estable para evitar detecciones triviales de automatización.
            launch_kwargs = {
                "headless": self.headless,
                "args": ["--disable-blink-features=AutomationControlled"],
            }
            if self.proxy and self.proxy.get("server"):
                launch_kwargs["proxy"] = self.proxy

            browser = await chromium.launch(**launch_kwargs)


            ua = random.choice(USER_AGENTS)
            context = await browser.new_context(
                viewport={"width": 1920, "height": 1080},
                user_agent=ua,
                locale="es-ES",
            )
            page = await context.new_page()

            # Limpieza básica: no persistir contexto
            await context.clear_cookies()

            try:
                await page.goto(self._tiktok_search_url(), wait_until="domcontentloaded")
                await page.wait_for_load_state("networkidle")
                await random_delay(1.5, 3.0)

                # Scroll infinito: vamos extrayendo tarjetas visibles
                prev_count = 0
                for _ in range(2000):
                    # obtener candidatos en viewport
                    candidates = await page.query_selector_all('a[href*="/video/" i]')

                    for cand in candidates:
                        if len(self._records) >= self.limit:
                            break

                        href = await safe_attr(cand, "href")
                        if not href:
                            continue

                        url = href if href.startswith("http") else "https://www.tiktok.com" + href
                        if url in self._seen_urls:
                            continue

                        # intentar extraer en el card (sin click) primero; si falla, hacemos click
                        record = await self._extract_from_url(page, url)  # hace click interna si requiere
                        if record and record.views >= self.min_views:
                            if record.url not in self._seen_urls:
                                self._seen_urls.add(record.url)
                                self._records.append(record)

                        if len(self._records) % 10 == 0 and len(self._records) > 0:
                            print(f"[progress] scraped={len(self._records)}")

                        await random_delay(1.0, 2.0)

                    if len(self._records) >= self.limit:
                        break

                    # scroll
                    await page.mouse.wheel(0, random.randint(800, 1400))
                    await random_delay(0.8, 1.8)

                    if len(self._records) == prev_count:
                        # si no crece, forzamos otro scroll
                        await page.wait_for_timeout(1500)
                    prev_count = len(self._records)

            except PlaywrightTimeoutError as e:
                logging.exception("Timeout: %s", e)
            except Exception as e:
                logging.exception("Error scraping: %s", e)
            finally:
                await browser.close()

        # persistencia
        insert_records(self.conn, self._records)
        stats["inserted"] = len(self._records)
        stats["scraped"] = len(self._records)
        stats["ended_at"] = utc_now_iso()

        # JSON/CSV backup
        self._write_json_backup()
        self._write_csv_export()

        return self._records, stats

    def _write_json_backup(self) -> None:
        """Exporta para el dashboard (schema: {"records": [...]})."""
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = self.json_dir / f"hooks_{ts}.json"

        payload = {
            "metadata": {
                "niche": self.niche,
                "limit": self.limit,
                "min_views": self.min_views,
                "scraped": len(self._records),
                "generated_at": utc_now_iso(),
            },
            "records": [asdict(r) for r in self._records],
        }
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def _write_csv_export(self) -> None:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = self.json_dir / f"hooks_{ts}.csv"

        if not self._records:
            out_path.write_text("", encoding="utf-8")
            return

        fieldnames = list(asdict(self._records[0]).keys())
        with out_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for r in self._records:
                writer.writerow(asdict(r))


    def _tiktok_search_url(self) -> str:
        q = self.niche.strip().replace(" ", "%20")
        # alternativa: usar /search?q=
        return f"https://www.tiktok.com/search?q={q}"

    async def _extract_from_url(self, page, url: str) -> Optional[HookRecord]:
        """Extrae datos del video.

        Incluye fallback para que el dashboard funcione aunque TikTok cambie DOM
        o existan pequeños bloqueos/redirects.
        """
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=20000)
            await page.wait_for_load_state("networkidle", timeout=20000)
            await random_delay(0.8, 1.6)

            canonical_url = page.url
            lower_url = (canonical_url or "").lower()
            if any(x in lower_url for x in ["captcha", "login", "signin", "oauth"]):
                return None

            # Nombre de usuario
            username = ""
            user_elem = await page.query_selector(
                '[data-e2e="user-unique-id" i], a[href*="/@" i], [class*="user" i] a'
            )
            if user_elem:
                username = await safe_text(user_elem)

            # Descripción / texto del video
            description = ""
            desc_el = await page.query_selector(
                '[data-e2e="browse-video-desc" i], [data-e2e="video-description" i], [class*="description" i]'
            )
            if desc_el:
                description = await safe_text(desc_el)

            # Likes
            likes = 0
            likes_el = await page.query_selector('[data-e2e*="like" i], [class*="like" i]')
            views_text_raw = ""
            if likes_el:
                likes_text = await safe_text(likes_el)
                likes = parse_number(likes_text)

            # Views (selectores)
            views = 0
            views_el = await page.query_selector('[data-e2e*="video-views" i], [class*="views" i]')
            if views_el:
                views_text_raw = await safe_text(views_el)
                views = parse_number(views_text_raw)

            # Fallback: sacar texto general del body y extraer un número con K/M
            if views <= 0:

                try:
                    body_text = clean_text(await page.inner_text("body"))
                except Exception:
                    body_text = ""

                if views <= 0 and body_text:
                    m = re.search(
                        r"(\d+[\d\.,]*\s*[KMBkmb]?)\s*(views|view|reproducciones)?",
                        body_text,
                        re.I,
                    )
                    if m:
                        candidate = m.group(1)
                        views_text_raw = candidate
                        views = parse_number(candidate)

                if likes <= 0 and body_text:
                    m2 = re.search(
                        r"(\d+[\d\.,]*\s*[KMBkmb]?)\s*(likes|like|me gusta)?",
                        body_text,
                        re.I,
                    )
                    if m2:
                        likes = parse_number(m2.group(1))

                if not description and body_text:
                    description = body_text[:300]

            hashtags_list = extract_hashtags(description)

            # Audio
            audio_name = ""
            audio_el = await page.query_selector('[data-e2e="audio-name" i], [class*="audio" i]')
            if audio_el:
                audio_name = await safe_text(audio_el)

            # Fecha publicada
            published_date = ""
            time_el = await page.query_selector('[data-e2e="time" i], time')
            if time_el:
                published_date = await safe_text(time_el)

            hook_text = (description or "").strip()[:150]
            hook_type = classify_hook(hook_text)

            if views < self.min_views:
                return None

            hashtags_json = json.dumps(hashtags_list, ensure_ascii=False)

            return HookRecord(
                url=canonical_url,
                views_text_raw=views_text_raw,
                views=views,
                likes=likes,
                description=(description or "").strip()[:300],
                hashtags=hashtags_json,
                audio_name=audio_name,
                username=username,
                published_date=published_date,
                hook_text=hook_text,
                hook_type=hook_type,
                niche=self.niche,
                created_at=utc_now_iso(),
            )

        except Exception:
            return None



def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        description="TikTok hooks scraper (Playwright) — genera data/hooks/hooks_*.json"
    )
    ap.add_argument("--niche", required=True, help="Ej: 'desarrollo personal' o 'fitness'")
    ap.add_argument("--limit", type=int, default=50)
    ap.add_argument("--min-views", type=int, default=10000)
    ap.add_argument("--headless", type=str, default="true", help="true/false")
    return ap.parse_args()


async def run_from_cli() -> int:
    logging.basicConfig(level=logging.INFO, format="[%(levelname)s] %(message)s")
    args = parse_args()
    headless = args.headless.lower() in ("1", "true", "yes", "y")

    scraper = TikTokHookScraper(
        niche=args.niche,
        limit=args.limit,
        min_views=args.min_views,
        headless=headless,
    )

    records, stats = await scraper.scrape()
    logging.info("Done. scraped=%s inserted=%s elapsed_n/a", len(records), stats.get("inserted"))
    logging.info("JSON output in: %s", scraper.json_dir)
    return 0


def main() -> None:
    try:
        asyncio.run(run_from_cli())
    except KeyboardInterrupt:
        return


if __name__ == "__main__":
    main()


