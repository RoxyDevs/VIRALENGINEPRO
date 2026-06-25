"""Viral Engine Dashboard
Visualización de hooks y métricas

Notas sobre el formato de datos:
- src/core/hook_miner.py genera archivos en data/hooks/hooks_*.json con:
  {"metadata": {...}, "records": [ ... HookRecord ... ]}
- Algunas versiones anteriores pudieron usar {"hooks": [...]}.
Este dashboard intenta soportar ambos.
"""

import json
import os
from datetime import datetime
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st
from plotly import graph_objects as go

# Asegura que `import src...` funcione cuando Streamlit se ejecuta desde /dashboard
import sys
ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

# Evita que Streamlit se quede preguntando métricas/usage en algunos entornos
os.environ.setdefault("STREAMLIT_BROWSER_GATHER_USAGE_STATS", "false")
os.environ.setdefault("STREAMLIT_USAGE_STATS_ENABLED", "false")



st.set_page_config(
    page_title="Viral Engine Pro - Dashboard",
    page_icon="🚀",
    layout="wide",
    initial_sidebar_state="expanded",
)


st.markdown(
    """
<style>
    .main-header {
        font-size: 3rem;
        font-weight: bold;
        color: #FF6B6B;
        text-align: center;
    }
    .metric-card {
        background-color: #f0f2f6;
        border-radius: 10px;
        padding: 20px;
        text-align: center;
    }
    .hook-card {
        background-color: white;
        border-left: 5px solid #FF6B6B;
        padding: 15px;
        margin: 10px 0;
        border-radius: 5px;
        box-shadow: 0 2px 4px rgba(0,0,0,0.1);
    }
    .views-badge {
        background-color: #4ECDC4;
        color: white;
        padding: 5px 10px;
        border-radius: 20px;
        font-weight: bold;
    }
</style>
""",
    unsafe_allow_html=True,
)


def _parse_hashtags(raw):
    """Normaliza hashtags a lista[str].

    - hook_miner.py guarda `hashtags` como JSON string serializado.
    - versiones viejas podrían guardarlo como lista directamente.
    """

    if raw is None:
        return []

    if isinstance(raw, list):
        return [str(x) for x in raw]

    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return []
        # intentar decodificar string JSON: ["a","b"]
        try:
            parsed = json.loads(s)
            if isinstance(parsed, list):
                return [str(x) for x in parsed]
        except Exception:
            pass

        # fallback simple: separar por comas o espacios
        # (no perfecto, pero evita romper UI)
        if "," in s:
            return [t.strip().lstrip("#") for t in s.split(",") if t.strip()]
        return [t.strip().lstrip("#") for t in s.split() if t.strip()]

    return []


def load_hooks() -> list[dict]:
    """Carga todos los hooks de los archivos JSON (data/hooks/hooks_*.json)."""

    hooks_dir = Path("data/hooks")
    all_hooks: list[dict] = []

    if not hooks_dir.exists():
        return []

    for json_file in sorted(hooks_dir.glob("hooks_*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            data = json.loads(json_file.read_text(encoding="utf-8"))

            # Compatibilidad: schema actual: {"records": [...]}
            if "records" in data and isinstance(data["records"], list):
                all_hooks.extend(data["records"])

            # Compatibilidad: schema viejo: {"hooks": [...]}
            elif "hooks" in data and isinstance(data["hooks"], list):
                all_hooks.extend(data["hooks"])

        except Exception as e:
            st.error(f"Error cargando {json_file}: {e}")

    # Normalización mínima para la UI
    normalized = []
    for h in all_hooks:
        if not isinstance(h, dict):
            continue

        # views/likes pueden venir como string
        for num_field in ("views", "likes"):
            if num_field in h and not isinstance(h[num_field], int):
                try:
                    h[num_field] = int(h[num_field])
                except Exception:
                    h[num_field] = 0

        if "hashtags" in h:
            h["hashtags"] = _parse_hashtags(h.get("hashtags"))
        else:
            h["hashtags"] = []

        h.setdefault("hook_type", "other")
        h.setdefault("niche", "")
        h.setdefault("hook_text", "")

        normalized.append(h)

    return normalized


def main():
    st.markdown(
        '<p class="main-header">🚀 Viral Engine Pro Dashboard</p>',
        unsafe_allow_html=True,
    )
    st.markdown("---")

    hooks = load_hooks()

    if not hooks:
        st.warning("⚠️ No se encontraron hooks. Ejecuta primero el scraper:")
        st.code("python3 src/core/hook_miner.py --niche 'tu nicho'", language="bash")
        return

    # Sidebar - Filtros
    st.sidebar.header("🔍 Filtros")

    niches = sorted({h.get("niche", "") for h in hooks})
    selected_niche = st.sidebar.selectbox("Seleccionar Nicho", ["Todos"] + niches)

    hook_types = sorted({h.get("hook_type", "other") for h in hooks})
    selected_types = st.sidebar.multiselect("Tipos de Hook", hook_types, default=hook_types)

    max_views = max(int(h.get("views", 0)) for h in hooks) if hooks else 0
    min_views = st.sidebar.slider("Views mínimas", min_value=0, max_value=max_views or 0, value=0, step=1000)

    # Aplicar filtros
    filtered_hooks = hooks
    if selected_niche != "Todos":
        filtered_hooks = [h for h in filtered_hooks if h.get("niche") == selected_niche]
    if selected_types:
        filtered_hooks = [h for h in filtered_hooks if h.get("hook_type") in selected_types]
    filtered_hooks = [h for h in filtered_hooks if int(h.get("views", 0)) >= int(min_views)]

    # Métricas principales
    col1, col2, col3, col4 = st.columns(4)

    with col1:
        st.metric(label="Total Hooks", value=len(filtered_hooks), delta=f"{len(hooks)} total")

    with col2:
        avg_views = int(sum(int(h.get("views", 0)) for h in filtered_hooks) / len(filtered_hooks)) if filtered_hooks else 0
        st.metric(label="Promedio Views", value=f"{avg_views:,}")

    with col3:
        max_f_views = max(int(h.get("views", 0)) for h in filtered_hooks) if filtered_hooks else 0
        st.metric(label="Máximo Views", value=f"{max_f_views:,}")

    with col4:
        total_hashtags = sum(len(h.get("hashtags", [])) for h in filtered_hooks)
        st.metric(label="Total Hashtags", value=total_hashtags)

    st.markdown("---")

    # Tabs
    tab1, tab2, tab3, tab4 = st.tabs(["📊 Análisis", "🎣 Hooks", "📈 Visualizaciones", "🔗 URL Analyzer"])


    with tab1:
        st.subheader("Distribución por Tipo de Hook")

        type_counts = {}
        for h in filtered_hooks:
            t = h.get("hook_type", "other")
            type_counts[t] = type_counts.get(t, 0) + 1

        fig_types = px.pie(
            values=list(type_counts.values()) if type_counts else [1],
            names=list(type_counts.keys()) if type_counts else ["—"],
            title="Tipos de Hook Más Comunes",
            color_discrete_sequence=px.colors.qualitative.Bold,
        )
        st.plotly_chart(fig_types, use_container_width=True, key="plot_types")

        st.subheader("Resumen por Tipo")
        summary_data = []
        for hook_type in hook_types:
            type_hooks = [h for h in filtered_hooks if h.get("hook_type") == hook_type]
            if type_hooks:
                views_list = [int(h.get("views", 0)) for h in type_hooks]
                summary_data.append(
                    {
                        "Tipo": hook_type,
                        "Cantidad": len(type_hooks),
                        "Promedio Views": int(sum(views_list) / len(views_list)),
                        "Max Views": max(views_list),
                    }
                )

        if summary_data:
            df_summary = pd.DataFrame(summary_data)
            st.dataframe(df_summary, use_container_width=True)

    with tab2:
        st.subheader("🎣 Top Hooks Virales")

        top_hooks = sorted(filtered_hooks, key=lambda x: int(x.get("views", 0)), reverse=True)[:20]

        for i, hook in enumerate(top_hooks, 1):
            hook_text = hook.get("hook_text", "")
            hook_type = str(hook.get("hook_type", "other")).upper()
            niche = hook.get("niche", "")
            views = int(hook.get("views", 0))
            hashtags = hook.get("hashtags", [])

            with st.container():
                st.markdown(
                    f"""
<div class="hook-card">
    <div style="display: flex; justify-content: space-between; align-items: center;">
        <span class="views-badge">#{i} | {views:,} views</span>
        <span style="color: #666; font-size: 0.9em;">{hook_type}</span>
    </div>
    <p style="margin-top: 10px; font-size: 1.1em; color: #333;">
        {hook_text[:200]}{'...' if len(hook_text) > 200 else ''}
    </p>
    <div style="margin-top: 10px;">
        <span style="color: #4ECDC4; font-weight: bold;">#{niche}</span>
        {" ".join([f'<span style="background-color: #f0f0f0; padding: 2px 8px; border-radius: 10px; margin-right: 5px; font-size: 0.8em;">#{tag}</span>' for tag in hashtags[:5]])}
    </div>
</div>
""",
                    unsafe_allow_html=True,
                )

                if st.button(f"📋 Copiar Hook #{i}", key=f"copy_{i}"):
                    st.code(hook_text, language=None)
                    st.success("¡Hook copiado!")

    with tab3:
        st.subheader("📈 Análisis de Views")

        if filtered_hooks:
            fig_hist = px.histogram(
                [int(h.get("views", 0)) for h in filtered_hooks],
                nbins=20,
                title="Distribución de Views",
                labels={"value": "Views", "count": "Cantidad de Hooks"},
                color_discrete_sequence=["#FF6B6B"],
            )
            st.plotly_chart(fig_hist, use_container_width=True, key="plot_hist")

            bubble_data = [
                {
                    "Views": int(h.get("views", 0)),
                    "Hashtags": len(h.get("hashtags", [])),
                    "Tipo": h.get("hook_type", "other"),
                    "Texto": (h.get("hook_text", "") or "")[:50],
                }
                for h in filtered_hooks
            ]

            df_bubble = pd.DataFrame(bubble_data)
            if not df_bubble.empty:
                fig_bubble = px.scatter(
                    df_bubble,
                    x="Hashtags",
                    y="Views",
                    color="Tipo",
                    size="Views",
                    hover_data=["Texto"],
                    title="Relación: Hashtags vs Views",
                    color_discrete_sequence=px.colors.qualitative.Bold,
                )
                st.plotly_chart(fig_bubble, use_container_width=True, key="plot_bubble_1")

        st.subheader("💾 Exportar Datos")
        if st.button("📥 Descargar CSV", key="download_csv_1"): 
            df_export = pd.DataFrame(filtered_hooks)
            # Convertir hashtags a string legible
            if "hashtags" in df_export.columns:
                df_export["hashtags"] = df_export["hashtags"].apply(lambda x: ",".join(x) if isinstance(x, list) else str(x))

            csv = df_export.to_csv(index=False)
            st.download_button(
                label="Descargar archivo CSV",
                data=csv,
                file_name=f"viral_hooks_{datetime.now().strftime('%Y%m%d')}.csv",
                mime="text/csv",
            )

    with tab4:

        st.subheader("🔗 URL Analyzer (Agencia Marketing Tech)")
        st.write(
            "Pegá una URL de **TikTok (video)** o **Instagram (perfil)**. "
            "Aunque no haya métricas públicas (en IG), el sistema genera un plan accionable: "
            "**nichos sugeridos**, **temas** y **hooks/guiones** para tus próximos posts."
        )

        from src.core.url_analyzer import analyze_url, detect_platform, result_to_dict

        url = st.text_input("URL (TikTok / Instagram)")
        headless = st.checkbox("Modo headless (sin ventana)", value=True)
        # En TikTok las views pueden variar mucho; evitar step fijo grande (ej: 0 o 1000).
        min_views = st.number_input(
            "Min views (solo TikTok - opcional)",
            min_value=0,
            value=0,
            step=100,
        )


        if st.button("⚡ Analizar URL", type="primary", key="analyze_url_btn") and url:

            import asyncio

            try:
                # detecta plataforma (TikTok/Instagram).
                platform = detect_platform(url)

                res = asyncio.run(analyze_url(url, headless=headless, min_views=int(min_views)))
                d = result_to_dict(res)

                st.markdown("---")

                st.subheader("Resultado")
                st.write(
                    {
                        "platform": d.get("platform"),
                        "url": d.get("url"),
                        "views": d.get("views"),
                        "likes": d.get("likes"),
                        "hook_type": d.get("hook_type"),
                    }
                )


                st.subheader("Texto detectado (bio/captions/description)")
                st.code(d.get("description", "")[:1400], language=None)

                st.subheader("Hook (tipo + idea base)")
                st.code(d.get("hook_text", ""), language=None)

                st.subheader("Hashtags")
                tags = d.get("hashtags") or []
                if tags:
                    st.write(", ".join([f"#{t}" for t in tags[:20]]))
                else:
                    st.write("(sin hashtags detectados)")


                    # Intentar parsear recomendaciones embebidas en description (para no romper schema)
                    rec_niches = []
                    rec_topics = []
                    rec_hook_ideas = {}

                    desc = d.get("description") or ""
                    # Robustecemos el parseo: el JSON embebido puede no contener exactamente "{\"niches\"".
                    try:
                        json_start = desc.find("{")
                        json_end = desc.rfind("}")
                        if json_start != -1 and json_end != -1 and json_end > json_start:
                            json_blob = desc[json_start : json_end + 1]
                            payload = json.loads(json_blob)
                            rec_niches = payload.get("niches") or []
                            rec_topics = payload.get("topics") or []
                            rec_hook_ideas = payload.get("hook_ideas") or {}
                    except Exception:
                        pass





                    st.subheader("🧠 Recomendaciones (Marketing Tech)\n")
                    if rec_niches:
                        selected_niche_ai = st.selectbox(
                            "Elegí el nicho recomendado",
                            options=rec_niches,
                            index=0,
                        )

                        st.markdown(f"**Nicho seleccionado:** {selected_niche_ai}")

                        if rec_topics:
                            st.subheader("Temas sugeridos")
                            st.write("✅ " + "\n✅ ".join(rec_topics[:12]))

                        st.subheader("Hooks sugeridos (ejemplos de caption) ")
                        if isinstance(rec_hook_ideas, dict) and rec_hook_ideas:
                            # ordenar por tamaño para mostrar más relevantes primero
                            ordered = sorted(rec_hook_ideas.items(), key=lambda kv: len(kv[1]), reverse=True)
                            for ht, caps in ordered[:6]:
                                if not caps:
                                    continue
                                st.markdown(f"\n**{str(ht).upper()}**")
                                st.code(caps[0], language=None)
                                st.caption("Ejemplo de caption listo para usar")
                        else:
                            st.info("No se pudieron generar hooks desde el texto extraído.")
                    else:
                        st.info(
                            "El sistema generó insights básicos, pero no pudo extraer recomendaciones embebidas. "
                            "Probá con otra URL o modo headless activado/desactivado."
                        )

                    st.subheader("Insights rápidos")
                    st.write(f"- Categoría estimada: **{d.get('hook_type') or 'other'}**")
                    st.write(
                        "- Para optimizar: mantené el hook en las primeras líneas (o caption inicial) y agregá un CTA claro al final."
                    )


                    # Persistencia
                    out_dir = Path("data/url_analyses")
                    out_dir.mkdir(parents=True, exist_ok=True)
                    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                    out_json = out_dir / f"analysis_{ts}.json"
                    out_json.write_text(json.dumps({"metadata": {"url": url, "headless": headless, "min_views": int(min_views), "platform": d.get('platform'), "generated_at": datetime.now().isoformat()}, "result": d}, ensure_ascii=False, indent=2), encoding="utf-8")

                    df = pd.DataFrame([d])
                    csv = df.to_csv(index=False)
                    st.download_button(
                        label="📥 Descargar CSV del análisis",
                        data=csv,
                        file_name=f"url_analysis_{ts}.csv",
                        mime="text/csv",
                    )

            except Exception as e:
                st.error(f"Error analizando URL: {e}")


        if filtered_hooks:
            fig_hist = px.histogram(
                [int(h.get("views", 0)) for h in filtered_hooks],
                nbins=20,
                title="Distribución de Views",
                labels={"value": "Views", "count": "Cantidad de Hooks"},
                color_discrete_sequence=["#FF6B6B"],
            )
            st.plotly_chart(fig_hist, use_container_width=True, key="plot_hist_2")

            bubble_data = [
                {
                    "Views": int(h.get("views", 0)),
                    "Hashtags": len(h.get("hashtags", [])),
                    "Tipo": h.get("hook_type", "other"),
                    "Texto": (h.get("hook_text", "") or "")[:50],
                }
                for h in filtered_hooks
            ]

            df_bubble = pd.DataFrame(bubble_data)
            if not df_bubble.empty:
                fig_bubble = px.scatter(
                    df_bubble,
                    x="Hashtags",
                    y="Views",
                    color="Tipo",
                    size="Views",
                    hover_data=["Texto"],
                    title="Relación: Hashtags vs Views",
                    color_discrete_sequence=px.colors.qualitative.Bold,
                )
                st.plotly_chart(fig_bubble, use_container_width=True, key="plot_bubble_2")

        st.subheader("💾 Exportar Datos")
        if st.button("📥 Descargar CSV", key="download_csv_2"): 
            df_export = pd.DataFrame(filtered_hooks)
            # Convertir hashtags a string legible
            if "hashtags" in df_export.columns:
                df_export["hashtags"] = df_export["hashtags"].apply(lambda x: ",".join(x) if isinstance(x, list) else str(x))

            csv = df_export.to_csv(index=False)
            st.download_button(
                label="Descargar archivo CSV",
                data=csv,
                file_name=f"viral_hooks_{datetime.now().strftime('%Y%m%d')}.csv",
                mime="text/csv",
            )


if __name__ == "__main__":
    main()

