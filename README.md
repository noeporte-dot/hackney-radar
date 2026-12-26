# Hackney Radar — Motor Web y Alertas de Alquiler para Julio

Motor web ligero (Python 3 estándar, **cero dependencias externas**) diseñado para encontrar **pisos de 1 habitación (y estudios con encanto)** en Londres:

- **Presupuesto:** hasta **£1,400/mes solo alquiler** (acepta hasta £1,500 etiquetados como *negociables a £1,400*).
- **Prioridad geográfica:** **Hackney Core** (E8, N16, E5, E9) → **Anillo 1** (Leyton, Leytonstone, Upper Clapton, Bow, Hackney Wick, Finsbury Park, Bethnal Green) → **Anillo 2** (Walthamstow, Harringay Ladder, Seven Sisters, Forest Gate).
- **Filtro anti-basura automático:** descarta *house shares*, habitaciones disfrazadas de estudio, *short lets*, *student only*, *lodgers*, precios fuera de rango y zonas fuera del Anillo 2.
- **Notificaciones por email solo si es importante:** envía alerta HTML lista para responder solo para joyas (Score ≥ 8.5, 1-Bed en Hackney Core ≤ £1,400 o Encanto excepcional cerca de Hackney).

## Arrancar en local

```bash
cd /Users/noeporte/.gemini/antigravity/scratch/hackney-radar
python3 server.py --port 8799
```

Abre `http://127.0.0.1:8799` en el navegador.

## Cómo activar alertas reales 100% automáticas (3 minutos)

1. Crea (o usa) una cuenta Gmail dedicada y genera una **Contraseña de aplicación** (App Password).
2. En la pestaña **🔗 Portales (Alertas 3 min)** abre los 5 enlaces pre-configurados (OpenRent, Rightmove, Zoopla, OnTheMarket y SpareRoom) y activa **Instant Email Alerts** hacia ese correo.
3. En la pestaña **⚙️ Email y Automatización**, introduce los datos IMAP/SMTP y el email de Julio, guarda y pulsa **Enviar email de prueba**.
4. También puedes pegar cualquier anuncio o correo manualmente en **+ Analizar / Pegar Piso** para puntuarlo al instante.
