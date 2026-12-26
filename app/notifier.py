"""
Email notification module for Hackney Radar.
Sends clean HTML alerts ONLY for high-priority ("Importante") listings.
"""

import html
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Dict, Tuple


def render_alert_html(listing: dict) -> str:
    title = html.escape(listing.get("title") or "Piso detectado")
    area = html.escape(listing.get("area") or "")
    postcode = html.escape(listing.get("postcode") or "")
    ring_label = html.escape(listing.get("ring_label") or "")
    portal = html.escape(listing.get("portal") or "")
    url = html.escape(listing.get("url") or "#")
    reason = html.escape(listing.get("important_reason") or "Oportunidad destacada")
    price = listing.get("price_pcm")
    price_str = f"£{price:,}/mes" if price else "Precio por confirmar"
    if listing.get("negotiable"):
        price_str += " (negociable a £1,400)"

    pros_html = "".join(f"<li style='margin:4px 0;'>✅ {html.escape(p)}</li>" for p in listing.get("pros", []))
    cons_html = "".join(f"<li style='margin:4px 0;'>⚠️ {html.escape(c)}</li>" for c in listing.get("cons", []))
    msg_esc = html.escape(listing.get("suggested_message") or "").replace("\n", "<br>")

    img_block = ""
    if listing.get("image_url"):
        img_block = (
            f"<img src='{html.escape(listing['image_url'])}' alt='{title}' "
            f"style='width:100%;max-height:240px;object-fit:cover;border-radius:10px;margin-bottom:14px;' />"
        )

    return f"""
    <div style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;max-width:600px;margin:0 auto;background:#0f1115;color:#f3f4f6;padding:24px;border-radius:14px;">
      <div style="font-size:12px;letter-spacing:1.2px;text-transform:uppercase;color:#f59e0b;font-weight:700;margin-bottom:6px;">
        JULIO JUAN BUSCA PISO · ALERTA IMPORTANTE
      </div>
      <h2 style="margin:0 0 8px 0;font-size:20px;line-height:1.3;color:#ffffff;">{title}</h2>
      <div style="color:#9ca3af;font-size:14px;margin-bottom:14px;">
        📍 {area} ({postcode}) · <strong>{ring_label}</strong> · {portal}
      </div>
      {img_block}
      <div style="display:flex;gap:12px;background:#1a1e26;padding:14px;border-radius:10px;margin-bottom:16px;">
        <div style="flex:1;">
          <div style="font-size:11px;color:#9ca3af;text-transform:uppercase;">Precio (solo alquiler)</div>
          <div style="font-size:20px;font-weight:700;color:#34d399;">{price_str}</div>
        </div>
        <div style="flex:1;">
          <div style="font-size:11px;color:#9ca3af;text-transform:uppercase;">Score Total</div>
          <div style="font-size:20px;font-weight:700;color:#fbbf24;">{listing.get('total_score')}/10</div>
        </div>
        <div style="flex:1;">
          <div style="font-size:11px;color:#9ca3af;text-transform:uppercase;">Encanto</div>
          <div style="font-size:20px;font-weight:700;color:#c084fc;">{listing.get('charm_score')}/10</div>
        </div>
      </div>

      <div style="background:#17211d;border-left:3px solid #34d399;padding:10px 14px;border-radius:6px;margin-bottom:14px;font-size:14px;">
        <strong>Motivo de alerta:</strong> {reason}
      </div>

      <ul style="padding-left:18px;margin:0 0 14px 0;font-size:14px;list-style:none;">
        {pros_html}
        {cons_html}
      </ul>

      <div style="margin:18px 0;">
        <a href="{url}" style="display:inline-block;background:#f59e0b;color:#111827;font-weight:700;text-decoration:none;padding:12px 20px;border-radius:8px;font-size:15px;">
          Ver anuncio ahora →
        </a>
      </div>

      <div style="background:#1a1e26;padding:14px;border-radius:10px;margin-top:16px;">
        <div style="font-size:12px;color:#9ca3af;margin-bottom:6px;text-transform:uppercase;">Mensaje listo para enviar (copiar y pegar)</div>
        <div style="font-size:13px;color:#e5e7eb;line-height:1.5;">{msg_esc}</div>
      </div>
    </div>
    """


def send_important_email(listing: dict, settings: Dict) -> Tuple[bool, str]:
    if not settings.get("email_alerts_enabled"):
        return False, "Alertas por email desactivadas en ajustes."

    recipient = (settings.get("recipient_email") or "").strip()
    smtp_host = (settings.get("smtp_host") or "smtp.gmail.com").strip()
    smtp_port = int(settings.get("smtp_port") or 587)
    smtp_user = (settings.get("smtp_user") or "").strip()
    smtp_pass = (settings.get("smtp_password") or "").strip()

    if not recipient or not smtp_user or not smtp_pass:
        return False, "Faltan datos SMTP o email de destino en Ajustes."

    price = listing.get("price_pcm")
    price_tag = f"£{price:,}" if price else "£?"
    subject = f"🔥 [{listing.get('total_score')}/10] {listing.get('property_type', '').upper()} en {listing.get('area')} ({price_tag}) — Julio Juan busca piso"

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = f"Julio Juan busca piso <{smtp_user}>"
    msg["To"] = recipient

    plain = (
        f"ALERTA IMPORTANTE — Julio Juan busca piso\n"
        f"{listing.get('title')}\n"
        f"Zona: {listing.get('area')} ({listing.get('ring_label')})\n"
        f"Precio: {price_tag}/mes | Score: {listing.get('total_score')}/10 | Encanto: {listing.get('charm_score')}/10\n"
        f"Motivo: {listing.get('important_reason')}\n"
        f"Enlace: {listing.get('url')}\n\n"
        f"Mensaje sugerido:\n{listing.get('suggested_message')}\n"
    )
    msg.attach(MIMEText(plain, "plain", "utf-8"))
    msg.attach(MIMEText(render_alert_html(listing), "html", "utf-8"))

    try:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as server:
            server.starttls()
            server.login(smtp_user, smtp_pass)
            server.sendmail(smtp_user, [recipient], msg.as_string())
        return True, f"Email enviado a {recipient}"
    except Exception as exc:
        return False, f"Error SMTP: {exc}"
