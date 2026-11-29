"""Notifications: e-mail (SMTP) and free WhatsApp options.

- Owner WhatsApp: CallMeBot (free personal API; the owner activates it once for their own number).
- Customer WhatsApp: no paid API - the admin page builds a wa.me link with a ready message that the
  owner sends from their own WhatsApp in one tap.
"""

from __future__ import annotations

import logging
import smtplib
import threading
import urllib.parse
import urllib.request
from email.message import EmailMessage

from .settings import Settings

log = logging.getLogger("printyz.notify")
OUTBOX: list[dict] = []          # used by the "memory" backend (tests / local preview)


def send_email(s: Settings, to: str, subject: str, body: str, html: str | None = None,
               attachments: list[tuple[str, bytes, str]] | None = None,
               inline: list[tuple[str, bytes, str]] | None = None, reply_to: str = "") -> None:
    """inline: images shown inside the HTML body, referenced as <img src="cid:NAME">."""
    msg = {"to": to, "subject": subject, "body": body, "html": html,
           "attachments": [a[0] for a in (attachments or [])], "inline": [i[0] for i in (inline or [])],
           "reply_to": reply_to}
    if s.email_backend == "memory":
        OUTBOX.append(msg)
        return
    if s.email_backend == "console" or not s.smtp_host:
        log.warning("EMAIL (not sent - no SMTP configured) to=%s subject=%s", to, subject)
        OUTBOX.append(msg)
        return

    def _send():
        try:
            deliver(s, to, subject, body, html, attachments, inline, reply_to)
            log.warning("email sent to %s: %s", to, subject)
        except Exception:  # noqa: BLE001 - a mail failure must never lose the order
            log.exception("email to %s failed", to)

    threading.Thread(target=_send, daemon=True).start()


def deliver(s: Settings, to: str, subject: str, body: str, html: str | None = None,
            attachments: list[tuple[str, bytes, str]] | None = None,
            inline: list[tuple[str, bytes, str]] | None = None, reply_to: str = "") -> None:
    """Send one message over SMTP now (raises on failure)."""
    m = EmailMessage()
    m["From"] = s.mail_from or s.smtp_user
    m["To"] = to
    if reply_to:
        m["Reply-To"] = reply_to
    m["Subject"] = subject
    m.set_content(body)
    if html:
        m.add_alternative(html, subtype="html")
        html_part = m.get_payload()[-1]
        for cid, data, mime in inline or []:
            maintype, subtype = mime.split("/", 1)
            html_part.add_related(data, maintype=maintype, subtype=subtype, cid=f"<{cid}>")
    for name, data, mime in attachments or []:
        maintype, subtype = mime.split("/", 1)
        m.add_attachment(data, maintype=maintype, subtype=subtype, filename=name)
    password = "".join(s.smtp_password.split())         # app passwords are often pasted with spaces
    if s.smtp_port == 465:
        smtp = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=30)
    else:
        smtp = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=30)
    with smtp:
        if s.smtp_port != 465:
            smtp.starttls()
        if s.smtp_user:
            smtp.login(s.smtp_user, password)
        smtp.send_message(m)


def email_status(s: Settings) -> dict:
    """What is configured (never the secrets themselves) - shown on the admin page."""
    return {"smtp": bool(s.smtp_host and s.smtp_user and s.smtp_password), "owner": s.owner_email,
            "host": s.smtp_host, "port": s.smtp_port, "user": s.smtp_user,
            "whatsapp": bool(s.owner_whatsapp and s.callmebot_apikey), "backend": s.email_backend}


def explain_error(e: Exception) -> str:
    """A readable Hebrew hint for the usual SMTP problems."""
    text = str(e)
    if isinstance(e, smtplib.SMTPAuthenticationError) or "535" in text or "534" in text:
        return ("Gmail דחה את ההתחברות: בדקו ש-PRINTYZ_SMTP_USER הוא כתובת ה-Gmail המלאה, "
                "ושב-PRINTYZ_SMTP_PASSWORD נמצאת סיסמת האפליקציה (16 אותיות) ולא הסיסמה הרגילה. "
                f"({text[:160]})")
    if isinstance(e, (TimeoutError, OSError)) and not isinstance(e, smtplib.SMTPException):
        return f"אין חיבור לשרת המייל: בדקו PRINTYZ_SMTP_HOST=smtp.gmail.com ו-PRINTYZ_SMTP_PORT=587. ({text[:160]})"
    return text[:300]


def whatsapp_owner(s: Settings, text: str) -> None:
    """Free WhatsApp message to the owner's own number via CallMeBot (if configured)."""
    if not (s.owner_whatsapp and s.callmebot_apikey) or s.email_backend == "memory":
        OUTBOX.append({"to": "whatsapp:owner", "subject": "", "body": text})
        return
    url = ("https://api.callmebot.com/whatsapp.php?" +
           urllib.parse.urlencode({"phone": s.owner_whatsapp, "text": text, "apikey": s.callmebot_apikey}))

    def _send():
        try:
            urllib.request.urlopen(url, timeout=20).read()
        except Exception:  # noqa: BLE001
            log.exception("WhatsApp notification failed")

    threading.Thread(target=_send, daemon=True).start()


def wa_link(phone: str, text: str) -> str:
    """https://wa.me link that opens WhatsApp with a ready message (Israeli 05x numbers -> 9725x)."""
    digits = "".join(ch for ch in phone if ch.isdigit())
    if digits.startswith("0"):
        digits = "972" + digits[1:]
    return f"https://wa.me/{digits}?text={urllib.parse.quote(text)}"
