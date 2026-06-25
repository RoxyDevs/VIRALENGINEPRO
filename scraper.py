#!/usr/bin/env python3
"""TikTok hooks scraper (ético) — Playwright + SQLite + JSON/CSV

Uso:
  pip install playwright pandas
  playwright install
  python3 scraper.py --niche "desarrollo personal" --limit 50 --min-views 10000 --headless false

Nota:
- TikTok cambia el DOM frecuentemente. Se requiere revisar/ajustar selectores si falla.
- No incluye bypass de CAPTCHA.
"""

import argparse
import asyncio
import json
import logging
import random
import sqlite3
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError


# -----------------------------
# Config
# -----------------------------

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:123.0) Gecko/20100101 Firefox/123.0",
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_3 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile Safari/604.1",
]

HOOK_TYPES = {
    "question": ["¿sabías", "por qué", "cómo", "cuál"],
    "story": ["nunca olvidé", "el día que", "historia", "cuando", "antes de"],
    "controversy": ["estoy cansado", "odio", "la verdad sobre", "nunca hagas", "lo peor"],
    "fomo": ["última oportunidad", "antes de que", "urgente", "no lo dejes para después", "ultimo"],
    "social_proof": ["millones", "todo el mundo", "viral", "la gente", "personas"],
    "curiosity_gap": ["esto es lo que", "lo que no te cuentan", "realmente"],
    "transformation": ["antes y después", "cambié", "pasé de", "ahora", "transformé"],
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def clean_text(s: str) -> str:
    return " ".join((s or "").split()).strip()


def parse_number(text: str) -> int:
    if not text:
        return 0
    t = text.strip().upper().replace(",", "")
    multipliers = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}
    for suf, mult in multipliers.items():
        if suf in t:
            num = "".join(ch for ch in t.replace(suf, "") if ch.isdigit() or ch == ".")
            return int(float(num) * mult) if num else 0
    digits = "".join(ch for ch in t if ch.isdigit())
    return int(digits) if digits else 0


def extract_hashtags(text: str) -> List[str]:
    import re

    return re.findall(r"#(\w+)", text or "")


def classify_hook(text: str) -> str:
    t = (text or "").lower()
    # prioridad de señales
    order = [
        "transformation",
        "question",
        "story",
        "controversy",
        "fomo",
        "social_proof",
        "curiosity_gap",
    ]
    for hook_type in order:
        for kw in HOOK_TYPES[hook_type]:
            if kw.lower() in t:
                return hook_type
    return "other"


# -----------------------------
# DB + export
# -----------------------------

CREATE_HOOKS_SQL = """
CREATE TABLE IF NOT EXISTS hooks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  url TEXT NOT NULL UNIQUE,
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


def init_db(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.execute(CREATE_HOOKS_SQL)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_hooks_niche ON hooks(niche);")
    conn.commit()
    return conn


def upsert_records(conn: sqlite3.Connection, records: List[Dict[str, Any]]) -> None:
    if not records:
        return
    with conn:
        conn.executemany(
            """
            INSERT OR IGNORE INTO hooks(
              url, views_text_raw, views, likes, description, hashtags,
              audio_name, username, published_date, hook_text, hook_type, niche, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    r["url"],
                    r["views_text_raw"],
                    r["views"],
                    r["likes"],
                    r["description"],
                    r["hashtags"],
                    r["audio_name"],
                    r["username"],
                    r["published_date"],
                    r["hook_text"],
                    r["hook_type"],
                    r["niche"],
                    r["created_at"],
                )
                for r in records
            ],
        )


def export_json(records: List[Dict[str, Any]], out_path: Path) -> None:
    out = {
        "metadata": {
            "generated_at": utc_now_iso(),
            "count": len(records),
        },
        "records": records,
    }
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")


def export_csv(records: List[Dict[str, Any]], out_path: Path) -> None:
    import csv

    if not records:
        out_path.write_text("", encoding="utf-8")
        return

    fieldnames = list(records[0].keys())
    with out_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in records:
            writer.writerow(r)


# -----------------------------
# Scraper
# -----------------------------


def random_delay(a: float, b: float) -> None:
    time.sleep(random.uniform(a, b))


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


@dataclass
class ScrapeConfig:
    niche: str
    limit: int
    min_views: int
    headless: bool
    headless_for_debug: bool
    max_per_hour: int
    filter_last_days: int


class TikTokHookScraper:
    def __init__(self, cfg: ScrapeConfig, base_dir: Path):
        self.cfg = cfg
        self.base_dir = base_dir
        self.data_dir = base_dir / "data"
        self.hooks_dir = self.data_dir / "hooks"
        self.hooks_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "viral_engine.db"
        self.conn = init_db(self.db_path)

        self._records: List[Dict[str, Any]] = []
        self._seen = set()

    def _search_url(self) -> str:
        q = self.cfg.niche.strip().replace(" ", "%20")
        return f"https://www.tiktok.com/search?q={q}"

    def _captcha_detected(self, page) -> bool:
        txt = "".join(page.url.lower() for _ in [0])
        # detección simple: si aparece en DOM algo de captcha
        # (TikTok puede cambiar; se deja heurística)
        return "captcha" in txt

    async def _extract_from_open_video_page(self, page, url: str) -> Optional[Dict[str, Any]]:
        # Abrimos el URL
        await page.goto(url, wait_until="domcontentloaded", timeout=20000)
        await page.wait_for_load_state("networkidle", timeout=20000)
        await asyncio.sleep(random.uniform(0.8, 1.5))

        # Filtro mínimo de CAPTCHA (pausa útil)
        if self._captcha_detected(page):
            raise RuntimeError("CAPTCHA detectado. Pausando para intervención humana.")

        canonical = page.url

        username = ""
        audio_name = ""
        published_date = ""
        description = ""
        views_text_raw = ""
        views = 0
        likes = 0

        # Selectores tolerantes (ajustar si falla)
        user_el = await page.query_selector('[data-e2e="user-unique-id" i]')
        if user_el:
            username = await safe_text(user_el)

        desc_el = await page.query_selector('[data-e2e="browse-video-desc" i], [data-e2e="video-description" i], [class*="description" i]')
        if desc_el:
            description = await safe_text(desc_el)

        views_el = await page.query_selector('[data-e2e*="video-views" i], [class*="views" i], text=/views/i')
        if views_el:
            views_text_raw = await safe_text(views_el)
            views = parse_number(views_text_raw)

        likes_el = await page.query_selector('[data-e2e*="like" i], [class*="like" i]')
        if likes_el:
            likes = parse_number(await safe_text(likes_el))

        audio_el = await page.query_selector('[data-e2e="audio-name" i], [class*="audio" i]')
        if audio_el:
            audio_name = await safe_text(audio_el)

        hook_text = (description or "").strip()[:150]
        hook_type = classify_hook(hook_text)
        hashtags = extract_hashtags(description)

        if views < self.cfg.min_views:
            return None

        return {
            "url": canonical,
            "views_text_raw": views_text_raw,
            "views": views,
            "likes": likes,
            "description": description[:300],
            "hashtags": json.dumps(hashtags, ensure_ascii=False),
            "audio_name": audio_name,
            "username": username,
            "published_date": published_date,
            "hook_text": hook_text,
            "hook_type": hook_type,
            "niche": self.cfg.niche,
            "created_at": utc_now_iso(),
        }

    async def run(self) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        started = time.time()
        scraped = 0

        # Rate limit: max X/h
        start_window = time.time()
        count_window = 0

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=self.cfg.headless)
            ua = random.choice(USER_AGENTS)
            context = await browser.new_context(
                viewport={"width": 1920, "height": 1080},
                user_agent=ua,
                locale="es-ES",
            )
            page = await context.new_page()
            await context.clear_cookies()

            try:
                await page.goto(self._search_url(), wait_until="domcontentloaded")
                await page.wait_for_load_state("networkidle", timeout=20000)
                await asyncio.sleep(random.uniform(1.5, 2.5))

                prev_len = 0
                for _ in range(2000):
                    anchors = await page.query_selector_all('a[href*="/video/" i], a[href*="/@" i]')
                    for a in anchors:
                        if len(self._records) >= self.cfg.limit:
                            break

                        href = await safe_attr(a, "href")
                        if not href:
                            continue

                        url = href if href.startswith("http") else "https://www.tiktok.com" + href
                        if url in self._seen:
                            continue

                        # Rate limiting
                        now = time.time()
                        if now - start_window > 3600:
                            start_window = now
                            count_window = 0
                        if count_window >= self.cfg.max_per_hour:
                            await asyncio.sleep(10)
                            continue

                        try:
                            record = await self._extract_from_open_video_page(page, url)
                            if record:
                                if record["url"] not in self._seen:
                                    self._seen.add(record["url"])
                                    self._records.append(record)
                                    scraped += 1
                                    count_window += 1
                                    if scraped % 10 == 0:
                                        print(f"[progress] scraped={scraped}")
                        except RuntimeError as e:
                            logging.error("Runtime error: %s", e)
                            raise
                        except Exception as e:
                            logging.warning("Extract error for %s: %s", url, e)
                            continue

                        await asyncio.sleep(random.uniform(1.0, 2.0))

                    if len(self._records) >= self.cfg.limit:
                        break

                    await page.mouse.wheel(0, random.randint(900, 1600))
                    await asyncio.sleep(random.uniform(0.9, 1.8))

                    if len(self._records) == prev_len:
                        await page.wait_for_timeout(1500)
                    prev_len = len(self._records)

            except PlaywrightTimeoutError as e:
                logging.exception("Timeout: %s", e)
            finally:
                await browser.close()

        # persist
        upsert_records(self.conn, self._records)

        ended = time.time()
        stats = {
            "niche": self.cfg.niche,
            "limit": self.cfg.limit,
            "min_views": self.cfg.min_views,
            "scraped": len(self._records),
            "elapsed_seconds": int(ended - started),
        }

        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        export_json(self._records, self.hooks_dir / f"hooks_{ts}.json")
        export_csv(self._records, self.hooks_dir / f"hooks_{ts}.csv")

        return self._records, stats


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser()
    ap.add_argument("--niche", required=True)
    ap.add_argument("--limit", type=int, default=50)
    ap.add_argument("--min-views", type=int, default=10000)
    ap.add_argument("--headless", type=str, default="false", help="true/false")
    ap.add_argument("--max-per-hour", type=int, default=50)
    ap.add_argument("--filter-last-days", type=int, default=7)
    return ap.parse_args()


def main():
    logging.basicConfig(level=logging.INFO, format="[%(levelname)s] %(message)s")
    args = parse_args()
    headless = args.headless.lower() in ("1", "true", "yes", "y")

    cfg = ScrapeConfig(
        niche=args.niche,
        limit=args.limit,
        min_views=args.min_views,
        headless=headless,
        headless_for_debug=not headless,
        max_per_hour=args.max_per_hour,
        filter_last_days=args.filter_last_days,
    )

    base_dir = Path(__file__).resolve().parent
    scraper = TikTokHookScraper(cfg=cfg, base_dir=base_dir)

    print("▶️ Starting scraper...")
    records, stats = asyncio.run(scraper.run())
    print("✅ Done")
    print("Stats:", stats)


if __name__ == "__main__":
    main()

