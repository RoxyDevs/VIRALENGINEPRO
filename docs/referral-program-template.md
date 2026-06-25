# Sistema de referidos — Viral Engine Pro

## Programa de afiliados

### Objetivo
Aumentar adquisición de clientes mediante referidos de aliados/creadores.

### Quién puede referir
- Clientes activos (por resultados demostrables)
- Partners (editores, growth agencies complementarias)
- Creadores con audiencia en nichos afines

### Estructura de comisiones (propuesta)
**Opción A (simple):**
- 10% del **Setup** cobrado por cada cliente referido
- 10% de la primera mensualidad si el cliente completa el mes 1

**Opción B (escalonada por permanencia):**
- 15% setup si el cliente completa 30 días
- +10% setup si completa 60 días

> Ajustable en contrato. La comisión aplica una vez que el cliente paga efectivamente.

## Automatización del seguimiento

### Flujo
1) Formulario de referido (link único): `ref/{code}`
2) Registro en base (Notion/Airtable/Supabase)
3) n8n crea lead en CRM + agenda secuencia
4) Si el lead compra, se dispara cálculo de comisión
5) Pago mensual a afiliados (manual o automatizado)

### Campos en CRM
- Affiliate code
- Nombre del referido
- Email/WhatsApp
- Estado (lead, cualificado, cliente, pagado)
- Monto setup
- Fecha de pago
- Monto comisión

## Plantilla de mensaje de afiliado

**Mensaje de invitación (WhatsApp/IG DM):**
Hola {Nombre}, estoy usando Viral Engine Pro para mejorar mi contenido. Si querés, te dejo mi link para ver la propuesta y reservar una llamada de 15–30 min.

Usá mi código: **{CODE}**.

