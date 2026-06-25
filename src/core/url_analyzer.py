"""URL Analyzer (MVP)

Objetivo:
- Dado un URL de TikTok, extraer métricas y contenido mínimo (description/text)
- Clasificar hook_type usando la lógica existente de hook_miner.py
- Persistir resultados para uso en el dashboard.

Nota:
- TikTok cambia DOM con frecuencia. Este MVP intenta usar selectores tolerantes.
- Este módulo NO hace bypass de CAPTCHA.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from playwright.async_api import async_playwright


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def clean_text(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip()


def parse_number(text: str) -> int:
    if not text:
        return 0
    t = text.strip().upper().replace(",", "")
    multipliers = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}

    for suffix, mult in multipliers.items():
        if suffix in t:
            num = re.sub(r"[^\d\.]", "", t.replace(suffix, ""))
            if not num or num == ".":
                return 0
            return int(float(num) * mult)

    digits = re.sub(r"[^\d]", "", t)
    return int(digits) if digits else 0


def extract_hashtags(text: str) -> List[str]:
    return re.findall(r"#(\w+)", text or "")


def classify_hook(text: str) -> str:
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


USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 13_6) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.2 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:123.0) Gecko/20100101 Firefox/123.0",
]


@dataclass
class UrlAnalysisResult:
    platform: str
    url: str
    analyzed_at: str

    title_or_caption: str
    hook_text: str
    hook_type: str
    hashtags: List[str]

    views: int
    likes: int
    description: str


def _is_tiktok_url(url: str) -> bool:
    u = (url or "").lower()
    return "tiktok.com" in u and "/video/" in u


def _normalize_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        return url
    # Si viene con parámetros, lo dejamos tal cual (TikTok redirect maneja).
    if url.startswith("//"):
        return "https:" + url
    return url


async def analyze_tiktok_url(
    url: str,
    *,
    headless: bool = True,
    min_views: int = 0,
    timeout_ms: int = 20000,
) -> UrlAnalysisResult:
    """Analiza un URL de TikTok.

    Retorna una estructura normalizada (métricas + hook_type + hashtags + texto).
    """

    url = _normalize_url(url)
    if not _is_tiktok_url(url):
        raise ValueError("URL no reconocida como TikTok video. Debe contener /video/.")

    ua = USER_AGENTS[0]
    # (MVP) elegimos la primera UA para consistencia.

    async with async_playwright() as p:
        chromium = p.chromium
        browser = await chromium.launch(
            headless=headless,
            args=["--disable-blink-features=AutomationControlled"],
        )

        context = await browser.new_context(
            viewport={"width": 1920, "height": 1080},
            user_agent=ua,
            locale="es-ES",
        )
        page = await context.new_page()
        await context.clear_cookies()

        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            await page.wait_for_load_state("networkidle", timeout=timeout_ms)
            await asyncio.sleep(0.8)

            canonical_url = page.url or url
            lower_url = canonical_url.lower()
            if any(x in lower_url for x in ["captcha", "login", "signin", "oauth"]):
                raise RuntimeError("CAPTCHA/login detectado. Pausa para intervención humana.")

            # Usuario + descripción
            username = ""
            user_el = await page.query_selector('[data-e2e="user-unique-id" i], a[href*="/@" i]')
            if user_el:
                username = await safe_text(user_el)

            description = ""
            desc_el = await page.query_selector(
                '[data-e2e="browse-video-desc" i], [data-e2e="video-description" i], [class*="description" i]'
            )
            if desc_el:
                description = await safe_text(desc_el)

            # Likes + views
            likes = 0
            likes_el = await page.query_selector('[data-e2e*="like" i], [class*="like" i]')
            likes_text_raw = ""
            if likes_el:
                likes_text_raw = await safe_text(likes_el)
                likes = parse_number(likes_text_raw)

            views = 0
            views_text_raw = ""
            views_el = await page.query_selector('[data-e2e*="video-views" i], [class*="views" i]')
            if views_el:
                views_text_raw = await safe_text(views_el)
                views = parse_number(views_text_raw)

            # Fallback: usar texto del body si no encontramos views
            if views <= 0:
                try:
                    body_text = clean_text(await page.inner_text("body"))
                except Exception:
                    body_text = ""

                if body_text:
                    m = re.search(
                        r"(\d+[\d\.,]*\s*[KMBkmb]?)\s*(views|view|reproducciones)?",
                        body_text,
                        re.I,
                    )
                    if m:
                        views = parse_number(m.group(1))

            if views < min_views:
                raise RuntimeError(f"Views insuficientes ({views}) vs min_views={min_views}")

            hashtags = extract_hashtags(description)
            hook_text = (description or "").strip()[:150]
            hook_type = classify_hook(hook_text)

            # title/caption: usamos descripción (por MVP)
            title_or_caption = (description or "").strip()[:200]

            return UrlAnalysisResult(
                platform="tiktok",
                url=canonical_url,
                analyzed_at=utc_now_iso(),
                title_or_caption=title_or_caption,
                hook_text=hook_text,
                hook_type=hook_type,
                hashtags=hashtags,
                views=views,
                likes=likes,
                description=(description or "").strip()[:300],
            )

        except PlaywrightTimeoutError as e:
            raise RuntimeError(f"Timeout analizando TikTok: {e}")
        finally:
            await browser.close()


def result_to_dict(res: UrlAnalysisResult) -> Dict[str, Any]:
    return asdict(res)


def detect_platform(url: str) -> str:
    u = (url or "").lower()
    if "tiktok.com" in u:
        return "tiktok"
    if "youtube.com" in u or "youtu.be" in u:
        return "youtube"
    if "instagram.com" in u:
        return "instagram"
    return "unknown"


def _extract_text_from_candidates(candidates: List[str]) -> str:
    # une y limpia para que sea legible por el motor de recomendaciones
    return clean_text(" ".join([c for c in candidates if c]))


def _infer_niche_and_topics(text: str) -> Tuple[List[str], List[str]]:
    """Heurística local (sin IA externa).

    Dado un texto (bio/captions), infiere:
    - nichos sugeridos (ranking)
    - temas sugeridos

    Nota: es intencionalmente simple para funcionar sin dependencias extra.
    """

    t = (text or "").lower()

    # Mapeo keyword -> niche
    niche_keywords: Dict[str, List[str]] = {
        "fitness": ["fitness", "entreno", "gym", "ejercicio", "fuerza", "abs", "rutina"],
        "skincare": ["skincare", "piel", "acné", "serum", "crema", "hidrat", "derm"],
        "bienestar/mental": ["ansiedad", "mental", "mente", "medit", "terapia", "autoestima", "emociones"],
        "finanzas personales": ["finanzas", "ahorro", "dinero", "inversion", "deuda", "presupuesto", "ingres"],
        "productividad": ["productividad", "hábitos", "habitos", "planner", "agenda", "objetivos", "focus"],
        "relaciones/amor": ["amor", "pareja", "relaciones", "toxic", "celos", "comunicación", "comunica"],
        "maternidad/familia": ["mamá", "mama", "bebé", "bebe", "hijos", "hijo", "familia", "crianza"],
        "marketing/creación": ["marketing", "ventas", "tiktok", "contenido", "creador", "copy", "branding", "audiencia"],
        "recetas/cocina": ["receta", "cocina", "cocin", "meal", "desayuno", "almuerzo", "cena"],
        "motivación/crecimiento": ["motiv", "crec", "disciplina", "habla", "supera", "mentalidad"],
    }

    niche_scores: Dict[str, int] = {k: 0 for k in niche_keywords.keys()}
    for niche, kws in niche_keywords.items():
        for kw in kws:
            if kw in t:
                niche_scores[niche] += 2
        # bonus por plural/variantes simples
        for kw in kws:
            if kw.endswith("s") and kw[:-1] in t:
                niche_scores[niche] += 1

    ranked = sorted(niche_scores.items(), key=lambda x: x[1], reverse=True)
    top_niches = [n for n, s in ranked if s > 0]

    if not top_niches:
        top_niches = ["marketing/creación"]

    # temas por nicho (plantillas)
    topics_by_niche: Dict[str, List[str]] = {
        "fitness": ["Rutinas por nivel", "Comida/definición", "Transformación", "Errores comunes", "Motivación diaria"],
        "skincare": ["Diagnóstico por tipo de piel", "Rutina paso a paso", "Antes y después", "Ingredientes clave", "Mitos del skincare"],
        "bienestar/mental": ["Ejercicios mentales", "Mindset", "Ansiedad/estrés", "Autoestima", "Prácticas diarias"],
        "finanzas personales": ["Ahorro práctico", "Deudas vs inversiones", "Presupuesto real", "Mentalidad financiera", "Plan 30 días"],
        "productividad": ["Hábitos", "Planificación", "Foco profundo", "Estructuras de contenido", "Gestión del tiempo"],
        "relaciones/amor": ["Comunicación", "Límites", "Señales de red flags", "Arreglos prácticos", "Guiones de conversación"],
        "maternidad/familia": ["Rutinas del hogar", "Crianza con calma", "Organización", "Auto-cuidado", "Tips realistas"],
        "marketing/creación": ["Estrategia de contenido", "Ganchos/hooks", "Ideación por nicho", "CTA y estructura", "Audiencia y retención"],
        "recetas/cocina": ["Recetas rápidas", "Desayunos", "Ideas saludables", "Cocina en lote", "Sustituciones"],
        "motivación/crecimiento": ["Disciplina", "Hábitos de éxito", "Reencuadre mental", "Historias", "Acción inmediata"],
    }

    selected = top_niches[:3]
    inferred_topics: List[str] = []
    for n in selected:
        inferred_topics.extend(topics_by_niche.get(n, []))

    # dedupe mantendo orden
    seen = set()
    inferred_topics_dedup = []
    for tp in inferred_topics:
        if tp not in seen:
            inferred_topics_dedup.append(tp)
            seen.add(tp)

    return top_niches[:3], inferred_topics_dedup[:12]


def _generate_hook_ideas(niche: str, topics: List[str], text_context: str) -> Dict[str, List[str]]:
    """Genera hooks sugeridos usando categorize_hook + templates de captions."""

    base_captions: Dict[str, str] = {
        "question": "¿Te pasa que…? (haz una pregunta directa basada en: {topic}). Aquí va la solución en 15s.",
        "story": "Nunca pensé que iba a pasar… pero con {topic} cambié todo. Esto fue lo que funcionó.",
        "transformation": "Antes: {before}. Después: {after}. El paso #1 para lograr {topic}.",
        "fomo": "Si estás intentando mejorar {topic} y no te está funcionando… es porque te falta esto (última oportunidad antes de abandonar).",
        "social_proof": "Miles de personas están usando {topic} porque… y no es por suerte. Aquí el patrón.",
        "curiosity_gap": "Lo que nadie te cuenta sobre {topic}: {gap}. Te lo resumo en 3 pasos.",
        "controversy": "Te voy a decir algo incómodo sobre {topic}: la verdad es esta. Si haces lo contrario, te estancas.",
        "other": "{topic}: 3 ideas prácticas para hoy. Guardá este video y probalo.",
    }

    # Elegir hook_types por contexto (simple): si el texto tiene preguntas, sube question.
    t = (text_context or "").lower()
    bonus = set()
    if "?" in t or "¿" in t:
        bonus.add("question")
    if "antes" in t and "después" in t:
        bonus.add("transformation")

    hook_types_order = [
        "transformation",
        "question",
        "story",
        "controversy",
        "fomo",
        "social_proof",
        "curiosity_gap",
        "other",
    ]

    if bonus:
        # mover first
        hook_types_order = list(bonus) + [h for h in hook_types_order if h not in bonus]

    topics_cycle = topics[:]
    if not topics_cycle:
        topics_cycle = ["{topic}"]

    ideas: Dict[str, List[str]] = {}
    for ht in hook_types_order[:5]:
        topic = topics_cycle.pop(0) if topics_cycle else "tema"
        template = base_captions.get(ht, base_captions["other"])

        # relleno rápido de transformación
        before = "todo me salía mal"
        after = "por fin tengo un sistema"
        gap = "el error #1 está en tu enfoque"

        cap = template.format(topic=topic, before=before, after=after, gap=gap)
        hook_type = ht

        # normalizar el hook_type por tu classify_hook sobre el caption (opcional)
        # (evita mismatch por templates)
        inferred_ht = classify_hook(cap)
        hook_type = inferred_ht if inferred_ht != "other" else ht

        ideas.setdefault(hook_type, [])
        ideas[hook_type].append(cap)

    return ideas


async def analyze_instagram_url(
    url: str,
    *,
    headless: bool = True,
    timeout_ms: int = 20000,
) -> UrlAnalysisResult:
    """Analiza un perfil de Instagram y genera recomendaciones.

    IMPORTANTE:
    - métricas (likes/views) no se garantizan.
    - el objetivo es extraer bio/name/captions y construir un plan de contenido.
    """

    url = (url or "").strip()
    if not url.lower().startswith("https://") and not url.lower().startswith("http://"):
        url = "https://" + url

    async with async_playwright() as p:
        chromium = p.chromium
        browser = await chromium.launch(
            headless=headless,
            args=["--disable-blink-features=AutomationControlled"],
        )

        context = await browser.new_context(
            viewport={"width": 1920, "height": 1080},
            user_agent=USER_AGENTS[0],
            locale="es-ES",
        )
        page = await context.new_page()
        await context.clear_cookies()

        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            await page.wait_for_load_state("networkidle", timeout=timeout_ms)
            await asyncio.sleep(0.8)

            lower_url = (page.url or url).lower()
            captcha_blocked = any(
                x in lower_url
                for x in ["checkpoint", "captcha", "login", "signin"]
            )

            # En Instagram, muchas veces aparece CAPTCHA/login y el scraping completo falla.
            # No queremos romper el flujo del dashboard: si está bloqueado, intentamos igual
            # extraer lo que sea visible (bio/name/text_context) y devolvemos un fallback.
            if captcha_blocked:
                # Devolver un fallback rápido (sin métricas), para no romper el dashboard.
                # Igual intentamos extraer algo visible abajo, pero si falla el flujo,
                # al menos mostramos insights mínimos.
                pass



            # Nombre
            display_name = ""
            # Bio
            bio = ""
            candidates: List[str] = []

            # Selectores robustos-ish (cambian con frecuencia)
            # Nombre / header
            name_el = await page.query_selector('h1 span, header section h1')
            if name_el:
                display_name = await safe_text(name_el)

            # Bio (div que contiene texto de perfil suele ser '._a9zr' etc; usamos fallback genérico)
            bio_el = await page.query_selector('section main div span, main section div span')
            if bio_el:
                bio = await safe_text(bio_el)

            # Mejor: intentar capturar varios spans alrededor del header
            header_text_el = await page.query_selector('header section div, header')
            if header_text_el:
                candidates.append(await safe_text(header_text_el))

            if display_name:
                candidates.append(display_name)
            if bio:
                candidates.append(bio)

            # Captions recientes: intentamos extraer textos visibles dentro de grid (no garantizado)
            post_texts: List[str] = []
            for sel in [
                'article span',
                'article div span',
                'article img[alt]',
            ]:
                els = await page.query_selector_all(sel)
                for el in els[:10]:
                    tx = await safe_text(el)
                    if tx and len(tx) > 3:
                        post_texts.append(tx)
                if post_texts:
                    break

            text_context = _extract_text_from_candidates(candidates + post_texts)[:2000]

            hashtags = extract_hashtags(text_context)
            hook_text = (text_context or "")[:150]
            hook_type = classify_hook(hook_text)

            # Recomendaciones de nicho/temas/hooks
            inferred_niches, inferred_topics = _infer_niche_and_topics(text_context)
            hook_ideas = _generate_hook_ideas(inferred_niches[0], inferred_topics, text_context)

            # Guardamos todo en el campo description para reutilizar UI sin romper schema.
            # (description: bio/captions resumidas) + embedded JSON de recomendaciones.
            recommendations_payload = {
                "niches": inferred_niches,
                "topics": inferred_topics,
                "hook_ideas": hook_ideas,
            }

            description = clean_text((bio or "").strip())[:300]
            description_with_rec = clean_text(description)
            description_with_rec = (description_with_rec + "\n\n" + json.dumps(recommendations_payload, ensure_ascii=False)).strip()[:1200]

            return UrlAnalysisResult(
                platform="instagram",
                url=url,
                analyzed_at=utc_now_iso(),
                title_or_caption=display_name[:200] if display_name else (bio[:200] if bio else ""),
                hook_text=hook_text,
                hook_type=hook_type,
                hashtags=hashtags,
                views=0,
                likes=0,
                description=description_with_rec,
            )

        except PlaywrightTimeoutError as e:
            raise RuntimeError(f"Timeout analizando Instagram: {e}")
        finally:
            await browser.close()


async def analyze_url(
    url: str,
    *,
    headless: bool = True,
    min_views: int = 0,
) -> UrlAnalysisResult:
    platform = detect_platform(url)
    if platform == "tiktok":
        return await analyze_tiktok_url(url, headless=headless, min_views=min_views)
    if platform == "instagram":
        return await analyze_instagram_url(url, headless=headless)

    raise NotImplementedError(
        f"Plataforma '{platform}' aún no implementada en MVP."
    )


