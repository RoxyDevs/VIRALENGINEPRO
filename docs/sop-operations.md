# SOP & Operaciones — Viral Engine Pro

## SOP 1: Minería de hooks
### Objetivo
Recolectar dataset de hooks del nicho y clasificarlos por tipo.

### Entrada
- Niche
- Límite (ej: 100)
- Filtro min views

### Proceso
1) Ejecutar scraper (configurable): JSON + CSV + SQLite
2) Normalizar números
3) Clasificar hook_type
4) QA manual: muestra aleatoria 10% y corregir categorías
5) Guardar dataset final (para scripts)

### Salida
- data/hooks/hooks_YYYYMMDD_HHMMSS.json
- data/hooks/hooks_YYYYMMDD_HHMMSS.csv
- SQLite updated

### Checklist QA
- [ ] Hooks incluyen promesa específica
- [ ] No “genérico motivacional”
- [ ] Hook_type coherente

---

## SOP 2: Generación de scripts + QA
### Objetivo
Convertir hooks ganadores en scripts listos para producción.

### Proceso
1) Para cada hook, generar hook micro + body + CTA
2) Forzar formato (AIDA + pausas)...
3) QA: evitar repetición de frases genéricas
4) Ajustar según feedback del cliente

### Salida
- data/scripts/scripts_batch.json

### Checklist QA
- [ ] 3–4 oraciones máximo
- [ ] CTA con urgencia ligera
- [ ] No incluye afirmaciones no verificables

---

## SOP 3: Producción de video (avatares)
### Objetivo
Generar videos según estilo aprobado.

### Proceso
1) Crear assets de voz (si aplica)
2) Generar/armar video + subtítulos
3) Control de calidad: legibilidad, timing, sync
4) Guardar artifacts

### Checklist QA
- [ ] Subtítulos sincronizados
- [ ] Frame legible en 9:16

---

## SOP 4: Publicación + scheduling
### Objetivo
Publicar con consistencia y medir.

### Proceso
1) Calendarizar por batch
2) Verificar publicación
3) Registrar ids/links para dashboard

---

## Gestión de proyectos (Notion/Airtable)
### Tablero recomendado
Columnas:
- Lead → Onboarding → Piloto → Iteración → Escalamiento → Report mensual

Campos:
- Cliente
- Plan (N1/N2/N3)
- Objetivo KPI
- Estado QA
- Links outputs
- Próxima revisión

---

## Checklists de calidad (resumen)
### Hook QA
- [ ] nicho presente
- [ ] tipo de hook correcto
- [ ] promesa clara

### Script QA
- [ ] estructura AIDA
- [ ] longitud correcta
- [ ] CTA accionable

### Video QA
- [ ] 9:16
- [ ] subtítulos legibles
- [ ] audio claro

