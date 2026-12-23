"""Mails por el hosting propio: SMTP para enviar, IMAP para leer, IA para interpretar.

- Cada mail enviado lleva "[OGSA-<exp>]" en el asunto y un Message-ID propio:
  las respuestas se asocian al expediente por el hilo (In-Reply-To/References)
  o por esa referencia.
- De la casilla solo se guardan los mails de un DS conocido (email del DS o de
  sus contactos) o que responden a un hilo nuestro. El resto se ignora.
- Los adjuntos recibidos van al Drive del expediente (carpeta "Mails recibidos").
"""
import base64
import email
import hashlib
import imaplib
import json
import re
import smtplib
import ssl
import threading
import time
from datetime import datetime
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.utils import getaddresses, make_msgid, parsedate_to_datetime, formataddr
from typing import Optional

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.database import SessionLocal
from ..models.crm import Distribuidor, ContactoDS, ETAPAS, ETAPA_CODIGOS
from ..models.expediente import Expediente
from ..models.mail import CasillaMail, PlantillaMail, EmailMensaje, ResumenComunicacion
from ..models.user import User

ETAPA_NOMBRE = dict(ETAPAS)
_RE_TAG = re.compile(r"\[OGSA-(\d+)\]")


# ── Contraseñas cifradas ──────────────────────────────────────────────────────

def _fernet():
    from cryptography.fernet import Fernet
    base = settings.MAIL_SECRET_KEY or settings.JWT_SECRET_KEY
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(base.encode()).digest()))


def cifrar(txt: str) -> str:
    return _fernet().encrypt(txt.encode()).decode()


def descifrar(txt: str) -> str:
    return _fernet().decrypt(txt.encode()).decode()


# ── Helpers ───────────────────────────────────────────────────────────────────

def _txt_header(v) -> str:
    if not v:
        return ""
    try:
        return str(make_header(decode_header(v)))
    except Exception:
        return str(v)


def emails_de(texto: str) -> list[str]:
    return [a.lower() for _, a in getaddresses([texto or ""]) if a and "@" in a]


def emails_ds(db: Session, ds_id: Optional[int]) -> list[str]:
    if not ds_id:
        return []
    ds = db.get(Distribuidor, ds_id)
    out = emails_de(ds.email or "") if ds else []
    for c in db.query(ContactoDS).filter(ContactoDS.distribuidor_id == ds_id).all():
        out += emails_de(c.email or "")
    return list(dict.fromkeys(out))


def casilla_general(db: Session) -> Optional[CasillaMail]:
    """La casilla de uso general del sistema (nunca la personal de alguien, salvo que sea la marcada como general)."""
    q = db.query(CasillaMail).filter(CasillaMail.activa == True)  # noqa: E712
    return (q.filter(CasillaMail.es_default == True).first()  # noqa: E712
            or q.filter(CasillaMail.user_id.is_(None)).order_by(CasillaMail.id).first())


def casilla_propia(db: Session, user_id: int) -> Optional[CasillaMail]:
    """La casilla de una persona: la que tiene asignada o la del correo con el que se creó su cuenta."""
    q = db.query(CasillaMail).filter(CasillaMail.activa == True)  # noqa: E712
    c = q.filter(CasillaMail.user_id == user_id).first()
    u = None if c else db.get(User, user_id)
    if u and u.email:
        c = q.filter(func.lower(CasillaMail.email) == u.email.strip().lower()).first()
    return c


def casilla_para(db: Session, exp: Optional[Expediente], user_id: Optional[int] = None) -> Optional[CasillaMail]:
    """La casilla de quien manda el mail; si no conectó la suya, la general. Nunca la de otra persona."""
    return (casilla_propia(db, user_id) if user_id else None) or casilla_general(db)


def asignar_remitente(db: Session, m: EmailMensaje, user_id: int) -> bool:
    """Un borrador sale desde la casilla de quien lo manda, no de quien lo armó (cambia también la firma)."""
    if m.direccion != "out" or m.estado not in ("pendiente", "error"):
        return False
    nueva = casilla_para(db, None, user_id)
    if not nueva or nueva.id == m.casilla_id:
        return False
    vieja = db.get(CasillaMail, m.casilla_id) if m.casilla_id else None
    cuerpo = (m.cuerpo or "").rstrip()
    firma_vieja = (vieja.firma or "").strip() if vieja else ""
    firma_nueva = (nueva.firma or "").strip()
    quitada = bool(firma_vieja) and cuerpo.endswith(f"\n{firma_vieja}")
    if quitada:
        cuerpo = cuerpo[:-len(firma_vieja)].rstrip()
    if firma_nueva and (quitada or not firma_vieja) and not cuerpo.endswith(firma_nueva):
        cuerpo = f"{cuerpo}\n\n{firma_nueva}"
    m.casilla_id, m.de, m.cuerpo = nueva.id, nueva.email, cuerpo
    return True


def con_referencia(asunto: str, exp_id: Optional[int]) -> str:
    if not exp_id or _RE_TAG.search(asunto or ""):
        return asunto or ""
    return f"{asunto} [OGSA-{exp_id}]"


def variables(db: Session, exp: Expediente, user_id: Optional[int] = None) -> dict:
    ds = db.get(Distribuidor, exp.distribuidor_id) if exp.distribuidor_id else None
    contacto = None
    if ds:
        contacto = db.query(ContactoDS).filter(ContactoDS.distribuidor_id == ds.id).first()
    auditor = db.get(User, exp.user_id)
    return {
        "ds": exp.nombre_distribuidor, "cuit": exp.cuit_distribuidor, "anio": exp.anio_analisis,
        "contacto": contacto.nombre if contacto else "", "auditor": auditor.nombre if auditor else "",
        "auditor_email": auditor.email if auditor else "",
        "etapa": ETAPA_NOMBRE.get(exp.etapa or "", ""), "fecha_hoy": datetime.now().strftime("%d/%m/%Y"),
        "expediente": exp.id,
        # Para los modelos de mails 2025
        "contactos": ", ".join(c.nombre for c in (db.query(ContactoDS).filter(ContactoDS.distribuidor_id == ds.id).all() if ds else []) if c.nombre),
        "periodo": f"01/01/{exp.anio_analisis} – 31/12/{exp.anio_analisis}",
        "meses_iva": f"09/{str(exp.anio_analisis)[-2:]} y 11/{str(exp.anio_analisis)[-2:]}",
        "remitente": (db.get(User, user_id).nombre if user_id and db.get(User, user_id) else ""),
    }


def render(texto: str, vars_: dict) -> str:
    out = re.sub(r"\{\{\s*(\w+)\s*\}\}", lambda m: str(vars_.get(m.group(1), m.group(0))), texto or "")
    return re.sub(r"(Estimad[oa]s)\s+,", r"\1,", out)   # sin contactos cargados: "Estimados,"


def faltantes(*textos: str) -> list[str]:
    """Variables que no se completan solas (las tiene que poner quien manda el mail)."""
    vistos = []
    for t in textos:
        for v in re.findall(r"\{\{\s*(\w+)\s*\}\}", t or ""):
            if v not in vistos:
                vistos.append(v)
    return vistos


DURACION_REUNION = {"bajada": 60, "cierre": 30}   # minutos (modelos 2026: 1 hora y 1/2 hora)


def link_meet_valido(link: Optional[str]) -> bool:
    """Link de Google Meet (las reuniones se crean a mano en meet.new)."""
    import re as _re
    return bool(_re.match(r"^https?://meet\.google\.com/\S+$", (link or "").strip(), _re.I))


def tipo_reunion(etapa: Optional[str]) -> str:
    return "cierre" if "CIERRE" in (etapa or "") else "bajada"


def _ics(msg: "EmailMensaje", casilla, exp: Optional[Expediente], tipo: str, inicio: datetime) -> str:
    """Invitación de calendario (la abre Google Calendar, Outlook, etc.). Hora de Argentina = UTC-3."""
    from datetime import timedelta
    utc = inicio + timedelta(hours=3)
    fin = utc + timedelta(minutes=DURACION_REUNION.get(tipo, 60))
    f = lambda d: d.strftime("%Y%m%dT%H%M%SZ")  # noqa: E731
    esc = lambda t: (t or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")  # noqa: E731
    titulo = f"Reunión de {'cierre' if tipo == 'cierre' else 'bajada de información'} - Auditoría Syngenta " \
             f"{exp.anio_analisis if exp else ''} - {exp.nombre_distribuidor if exp else ''}"
    link = (msg.reunion or {}).get("link") or ""
    lineas = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//O&G//Auditorias//ES", "METHOD:REQUEST", "BEGIN:VEVENT",
              f"UID:og-{msg.expediente_id}-{tipo}-{f(utc)}@og", f"DTSTAMP:{f(datetime.utcnow())}",
              f"DTSTART:{f(utc)}", f"DTEND:{f(fin)}", f"SUMMARY:{esc(titulo)}",
              f"DESCRIPTION:{esc(('Link de la video llamada: ' + link) if link else titulo)}"]
    if link:
        lineas.append(f"LOCATION:{esc(link)}")
    lineas.append(f"ORGANIZER;CN={esc(casilla.nombre)}:mailto:{casilla.email}")
    for d in emails_de(msg.para) + emails_de(msg.cc or ""):
        lineas.append(f"ATTENDEE;ROLE=REQ-PARTICIPANT;RSVP=TRUE:mailto:{d}")
    lineas += ["END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(lineas) + "\r\n"


def _titulo_reunion(exp, tipo: str) -> str:
    return (f"Reunión de {'cierre' if tipo == 'cierre' else 'bajada de información'} - Auditoría Syngenta "
            f"{exp.anio_analisis if exp else ''} - {exp.nombre_distribuidor if exp else ''}")


def _attr(v: str) -> str:
    import html as _h
    return _h.escape(v, quote=True)


def _links_calendario(msg, exp, tipo: str, inicio: datetime) -> tuple[str, str]:
    """Links que abren Google Calendar / Outlook con la reunión ya completa (por si el
    programa de mail del DS no muestra la invitación .ics)."""
    from datetime import timedelta
    from urllib.parse import urlencode
    utc = inicio + timedelta(hours=3)
    fin = utc + timedelta(minutes=DURACION_REUNION.get(tipo, 60))
    link = (msg.reunion or {}).get("link") or ""
    titulo, det = _titulo_reunion(exp, tipo), (f"Link de la video llamada: {link}" if link else "")
    g = "https://calendar.google.com/calendar/render?" + urlencode({
        "action": "TEMPLATE", "text": titulo, "dates": f"{utc:%Y%m%dT%H%M%SZ}/{fin:%Y%m%dT%H%M%SZ}",
        "details": det, "location": link})
    o = "https://outlook.office.com/calendar/0/deeplink/compose?" + urlencode({
        "path": "/calendar/action/compose", "rru": "addevent", "subject": titulo,
        "startdt": f"{utc:%Y-%m-%dT%H:%M:%SZ}", "enddt": f"{fin:%Y-%m-%dT%H:%M:%SZ}", "body": det, "location": link})
    return g, o


def _inicio_reunion(msg) -> Optional[datetime]:
    try:
        v = (msg.reunion or {}).get("inicio")
        return datetime.fromisoformat(v) if v else None
    except Exception:
        return None


def a_html(texto: str) -> str:
    """Cuerpo con formato: **negrita** y saltos de línea (las viñetas "• " quedan tal cual)."""
    import html as _h
    t = _h.escape(texto or "")
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    return ('<div style="font-family:Calibri,Arial,sans-serif;font-size:11pt;color:#000">'
            + t.replace("\n", "<br>\n") + "</div>")


# ── Borradores por etapa ──────────────────────────────────────────────────────

def armar_desde_plantilla(db: Session, exp: Expediente, pl: PlantillaMail, user_id: Optional[int]) -> EmailMensaje:
    v = variables(db, exp, user_id)
    casilla = casilla_para(db, exp, user_id)
    if pl.destinatario == "ds":
        para = ", ".join(emails_ds(db, exp.distribuidor_id))
    elif pl.destinatario == "fijo":
        para = pl.para_fijo or ""
    else:
        para = ""
    m = EmailMensaje(
        casilla_id=casilla.id if casilla else None, direccion="out", estado="pendiente",
        expediente_id=exp.id, distribuidor_id=exp.distribuidor_id, plantilla_id=pl.id, etapa=exp.etapa,
        de=casilla.email if casilla else "", para=para, cc=pl.cc or "",
        asunto=con_referencia(render(pl.asunto, v), exp.id),
        cuerpo=render(pl.cuerpo, v) + (("\n\n" + casilla.firma) if casilla and casilla.firma else ""),
        user_id=user_id, adjuntos=[],
    )
    db.add(m)
    return m


def completar_destinatario(db: Session, m: EmailMensaje) -> bool:
    """Un borrador armado antes de cargar los contactos del DS se completa solo: destinatario y saludo.
    Solo toca lo que sigue vacío, así no pisa lo que ya escribió quien lo revisa."""
    if m.direccion != "out" or m.estado not in ("pendiente", "error") or not (m.expediente_id and m.plantilla_id):
        return False
    pl = db.get(PlantillaMail, m.plantilla_id)
    exp = db.get(Expediente, m.expediente_id)
    if not pl or not exp or pl.destinatario != "ds":
        return False
    cambio = False
    if not (m.para or "").strip():
        para = ", ".join(emails_ds(db, exp.distribuidor_id))
        if para:
            m.para, cambio = para, True
    if "{{contactos}}" in (pl.cuerpo or "").replace(" ", ""):
        nombres = variables(db, exp)["contactos"]
        nuevo = re.sub(r"(?m)^(Estimad[oa]s),", lambda g: f"{g.group(1)} {nombres},", m.cuerpo or "", count=1)
        if nombres and nuevo != m.cuerpo:
            m.cuerpo, cambio = nuevo, True
    return cambio


def borrador_por_etapa(db: Session, exp: Expediente, user_id: Optional[int],
                       etapa: Optional[str] = None) -> list[EmailMensaje]:
    """Deja listo (para aprobar) el mail de la plantilla de una etapa."""
    pls = db.query(PlantillaMail).filter(PlantillaMail.etapa == (etapa or exp.etapa), PlantillaMail.activa == True).all()  # noqa: E712
    return [armar_desde_plantilla(db, exp, pl, user_id) for pl in pls]


# ── Envío (SMTP) ──────────────────────────────────────────────────────────────

def _smtp(c: CasillaMail):
    ctx = ssl.create_default_context()
    if c.smtp_seguridad == "ssl":
        s = smtplib.SMTP_SSL(c.smtp_host, c.smtp_port or 465, context=ctx, timeout=30)
    else:
        s = smtplib.SMTP(c.smtp_host, c.smtp_port or 587, timeout=30)
        if c.smtp_seguridad == "starttls":
            s.starttls(context=ctx)
    s.login(c.usuario, descifrar(c.password_enc))
    return s


def _imap(c: CasillaMail):
    m = imaplib.IMAP4_SSL(c.imap_host, c.imap_port or 993, ssl_context=ssl.create_default_context())
    m.login(c.usuario, descifrar(c.password_enc))
    return m


def probar_casilla(c: CasillaMail) -> dict:
    out = {}
    try:
        s = _smtp(c); s.quit(); out["smtp"] = "ok"
    except Exception as e:
        out["smtp"] = f"error: {e}"
    try:
        m = _imap(c); m.select("INBOX", readonly=True); m.logout(); out["imap"] = "ok"
    except Exception as e:
        out["imap"] = f"error: {e}"
    return out


def _carpeta_enviados(m) -> Optional[str]:
    typ, data = m.list()
    if typ != "OK":
        return None
    nombres = []
    for raw in data or []:
        linea = raw.decode(errors="ignore") if isinstance(raw, bytes) else str(raw)
        nombre = linea.split(' "/" ')[-1].split(' "." ')[-1].strip().strip('"')
        if "\\Sent" in linea:
            return nombre
        nombres.append(nombre)
    for cand in ("INBOX.Sent", "Sent", "INBOX.Enviados", "Enviados", "Sent Items", "INBOX.Sent Items"):
        if cand in nombres:
            return cand
    return None


def enviar(db: Session, msg: EmailMensaje, archivos: list[tuple[str, bytes]] = ()) -> None:
    c = db.get(CasillaMail, msg.casilla_id) if msg.casilla_id else None
    if not c:
        raise ValueError("No hay casilla configurada para enviar")
    para = emails_de(msg.para)
    if not para:
        raise ValueError("Falta el destinatario")
    falta = faltantes(msg.asunto, msg.cuerpo)
    if falta:
        raise ValueError("Completá antes de enviar: " + ", ".join(f.replace("_", " ") for f in falta))
    if (msg.reunion or {}).get("inicio") and not link_meet_valido((msg.reunion or {}).get("link")):
        raise ValueError("La reunión lleva el link de Meet (https://meet.google.com/…): crealo en meet.new y pegalo")
    em = EmailMessage()
    em["From"] = formataddr((c.nombre, c.email))
    em["To"] = ", ".join(para)
    if msg.cc:
        em["Cc"] = ", ".join(emails_de(msg.cc))
    em["Subject"] = con_referencia(msg.asunto, msg.expediente_id)
    dominio = c.email.split("@")[-1]
    msg.message_id = msg.message_id or make_msgid(domain=dominio)
    em["Message-ID"] = msg.message_id
    if msg.in_reply_to:
        em["In-Reply-To"] = msg.in_reply_to
        em["References"] = (msg.referencias or msg.in_reply_to)
    em["Date"] = email.utils.formatdate(localtime=True)
    # Mail de programación de reunión: lleva la invitación de calendario y links para agendarla
    inicio = _inicio_reunion(msg)
    exp_r = db.get(Expediente, msg.expediente_id) if msg.expediente_id else None
    pl_r = db.get(PlantillaMail, msg.plantilla_id) if msg.plantilla_id else None
    tipo_r = tipo_reunion((pl_r.etapa if pl_r else None) or msg.etapa)
    texto, html = (msg.cuerpo or "").replace("**", ""), a_html(msg.cuerpo)
    if inicio:
        g, o = _links_calendario(msg, exp_r, tipo_r, inicio)
        texto += f"\n\nAgregar a Google Calendar: {g}\nAgregar a Outlook: {o}"
        boton = ('<a href="{}" style="display:inline-block;border:1px solid #c7c7c7;border-radius:6px;padding:6px 12px;'
                 'margin:0 8px 0 0;color:#1f1f1f;text-decoration:none;font-family:Calibri,Arial,sans-serif;font-size:10.5pt">{}</a>')
        html += ('<div style="margin-top:14px">' + boton.format(_attr(g), "Agregar a Google Calendar")
                 + boton.format(_attr(o), "Agregar a Outlook") + "</div>")
    em.set_content(texto)
    em.add_alternative(html, subtype="html")
    for nombre, contenido in archivos:
        em.add_attachment(contenido, maintype="application", subtype="octet-stream", filename=nombre)
    if inicio:
        em.add_attachment(_ics(msg, c, exp_r, tipo_r, inicio), subtype="calendar",
                          filename="invitacion.ics", params={"method": "REQUEST"})
    s = _smtp(c)
    try:
        s.send_message(em, to_addrs=para + emails_de(msg.cc or ""))
    finally:
        s.quit()
    msg.estado, msg.error, msg.fecha, msg.de = "enviado", None, datetime.utcnow(), c.email
    msg.asunto = em["Subject"]
    if inicio and exp_r:
        from ..models.reunion import Reunion
        db.add(Reunion(expediente_id=exp_r.id, tipo=tipo_r, inicio=inicio, duracion_min=DURACION_REUNION.get(tipo_r, 60),
                       link=(msg.reunion or {}).get("link") or None, mail_id=msg.id, creado_por=msg.user_id))
    # CRM: el primer mail que le llega al DS marca el "Contacto inicial"
    if msg.expediente_id and set(para + emails_de(msg.cc or "")) & set(emails_ds(db, msg.distribuidor_id)):
        try:
            from .crm_service import avanzar_a
            exp = db.get(Expediente, msg.expediente_id)
            if exp:
                avanzar_a(db, exp, "CONTACTADO", "Automático: se envió el primer mail al DS",
                          msg.user_id, armar_borrador=False)
        except Exception as e:
            print(f"[crm] contacto inicial: {e}")
    # Mail estándar que lleva a un estado (ej. programación de la reunión de bajada)
    if msg.expediente_id and msg.plantilla_id:
        try:
            from ..models.crm import ETAPAS_POR_MAIL
            from .crm_service import avanzar_a
            pl = db.get(PlantillaMail, msg.plantilla_id)
            exp = db.get(Expediente, msg.expediente_id)
            if pl and exp and pl.etapa in ETAPAS_POR_MAIL:
                avanzar_a(db, exp, pl.etapa, f"Automático: se envió el mail «{pl.nombre}»", msg.user_id,
                          armar_borrador=False)
        except Exception as e:
            print(f"[crm] mail estándar → estado: {e}")
    # Copia en "Enviados" de la casilla (el SMTP del hosting no la guarda solo)
    try:
        m = _imap(c)
        carpeta = _carpeta_enviados(m)
        if carpeta:
            m.append(f'"{carpeta}"', "\\Seen", imaplib.Time2Internaldate(time.time()), em.as_bytes())
        m.logout()
    except Exception as e:
        print(f"[mail] no se pudo copiar a Enviados: {e}")


# ── Lectura (IMAP) ────────────────────────────────────────────────────────────

def _cuerpo_texto(em) -> str:
    texto, html = "", ""
    for part in em.walk() if em.is_multipart() else [em]:
        if part.get_content_maintype() == "multipart" or part.get_filename():
            continue
        try:
            payload = part.get_payload(decode=True) or b""
            txt = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        except Exception:
            continue
        if part.get_content_type() == "text/plain" and not texto:
            texto = txt
        elif part.get_content_type() == "text/html" and not html:
            html = txt
    if not texto and html:
        texto = re.sub(r"<(br|/p|/div)[^>]*>", "\n", html, flags=re.I)
        texto = re.sub(r"<[^>]+>", "", texto)
        texto = re.sub(r"&nbsp;", " ", texto)
    return texto.strip()


def _adjuntos(em) -> list[tuple[str, bytes]]:
    out = []
    for part in em.walk():
        nombre = part.get_filename()
        if nombre:
            data = part.get_payload(decode=True)
            if data:
                out.append((_txt_header(nombre), data))
    return out


def _asociar(db: Session, de: str, asunto: str, in_reply_to: str, refs: str):
    """(expediente_id, distribuidor_id) o (None, None) si el mail no es de un DS."""
    ids = re.findall(r"<[^>]+>", f"{in_reply_to or ''} {refs or ''}")
    if ids:
        previo = db.query(EmailMensaje).filter(EmailMensaje.message_id.in_(ids)).order_by(EmailMensaje.id.desc()).first()
        if previo and previo.expediente_id:
            return previo.expediente_id, previo.distribuidor_id
    m = _RE_TAG.search(asunto or "")
    if m:
        exp = db.get(Expediente, int(m.group(1)))
        if exp:
            return exp.id, exp.distribuidor_id
    remitente = (emails_de(de) or [""])[0]
    if not remitente:
        return None, None
    ds_ids = {d.id for d in db.query(Distribuidor).filter(Distribuidor.email.ilike(f"%{remitente}%")).all()}
    ds_ids |= {c.distribuidor_id for c in db.query(ContactoDS).filter(ContactoDS.email.ilike(f"%{remitente}%")).all()}
    if not ds_ids:
        return None, None
    ds_id = sorted(ds_ids)[0]
    # El expediente más reciente de ese DS que no esté cerrado
    exp = db.query(Expediente).filter(Expediente.distribuidor_id.in_(ds_ids), or_(Expediente.etapa.is_(None), Expediente.etapa != "FIN")) \
        .order_by(Expediente.anio_analisis.desc(), Expediente.id.desc()).first()
    return (exp.id if exp else None), (exp.distribuidor_id if exp else ds_id)


def leer_casilla(db: Session, c: CasillaMail) -> int:
    """Lee los mails nuevos del INBOX. La primera vez solo marca el punto de
    partida (no importa la historia de la casilla)."""
    m = _imap(c)
    nuevos = 0
    try:
        typ, data = m.select("INBOX", readonly=True)
        typ, uv = m.response("UIDVALIDITY")
        uidvalidity = int(uv[0]) if uv and uv[0] else None
        typ, data = m.uid("search", None, "ALL")
        uids = [int(x) for x in (data[0] or b"").split()]
        if c.ultimo_uid is None or (uidvalidity and c.uidvalidity and uidvalidity != c.uidvalidity):
            c.ultimo_uid = max(uids) if uids else 0
            c.uidvalidity = uidvalidity
            return 0
        for uid in [u for u in uids if u > (c.ultimo_uid or 0)]:
            typ, d = m.uid("fetch", str(uid), "(BODY.PEEK[])")   # PEEK: no lo marca como leído
            raw = next((p[1] for p in d if isinstance(p, tuple)), None)
            c.ultimo_uid = uid
            if not raw:
                continue
            em = email.message_from_bytes(raw)
            msg_id = (em.get("Message-ID") or "").strip()
            if msg_id and db.query(EmailMensaje).filter(EmailMensaje.message_id == msg_id).first():
                continue
            de, asunto = _txt_header(em.get("From")), _txt_header(em.get("Subject"))
            exp_id, ds_id = _asociar(db, de, asunto, em.get("In-Reply-To"), em.get("References"))
            if not ds_id and not exp_id:
                continue   # no es de un DS ni de un hilo nuestro: no se guarda
            try:
                fecha = parsedate_to_datetime(em.get("Date")).replace(tzinfo=None)
            except Exception:
                fecha = datetime.utcnow()
            msg = EmailMensaje(
                casilla_id=c.id, direccion="in", estado="recibido", expediente_id=exp_id, distribuidor_id=ds_id,
                de=de, para=_txt_header(em.get("To")), cc=_txt_header(em.get("Cc")), asunto=asunto,
                cuerpo=_cuerpo_texto(em)[:50000], message_id=msg_id, in_reply_to=em.get("In-Reply-To"),
                referencias=em.get("References"), fecha=fecha, imap_uid=uid, adjuntos=[],
            )
            db.add(msg)
            db.flush()
            msg.adjuntos = _guardar_adjuntos(db, msg, _adjuntos(em))
            db.commit()
            nuevos += 1
            try:
                interpretar(db, msg)
            except Exception as e:
                print(f"[mail] IA no pudo interpretar el mail {msg.id}: {e}")
        return nuevos
    finally:
        c.ultima_lectura = datetime.utcnow()
        try:
            m.logout()
        except Exception:
            pass


def _guardar_adjuntos(db: Session, msg: EmailMensaje, archivos: list) -> list:
    out = []
    from . import drive_service as drive
    exp = db.get(Expediente, msg.expediente_id) if msg.expediente_id else None
    for nombre, data in archivos:
        item = {"nombre": nombre, "size": len(data), "drive_id": None}
        if exp and drive.drive_configurado():
            try:
                f = drive.subir(db, exp, nombre, data, None, subcarpeta="Bases de datos")
                item["drive_id"] = f.id
            except Exception as e:
                print(f"[mail] adjunto '{nombre}' no se pudo guardar en el Drive: {e}")
        out.append(item)
    if exp and any(i["drive_id"] for i in out):
        from .crm_service import info_recibida
        info_recibida(db, exp, "adjuntos del mail «" + (msg.asunto or "")[:80] + "»: "
                      + ", ".join(i["nombre"] for i in out if i["drive_id"]))
    return out


# ── IA: interpretación y resumen ──────────────────────────────────────────────

SYSTEM_MAIL = """Sos asistente de O&G (Outsourcing y Gestión SA), una auditora que audita distribuidores (DS) de Syngenta.
Te paso un mail recibido de un DS, el resumen previo de la comunicación con ese DS y la etapa
actual del expediente. Respondé SOLO un JSON con:
{
 "resumen_mail": "1-2 oraciones: qué dice o pide el mail",
 "intencion": "confirma_fecha|propone_fecha|envia_datos|pide_info|consulta|rechaza|demora|otro",
 "fechas": [{"fecha": "AAAA-MM-DD o texto", "que": "reunión de bajada, entrega, etc."}],
 "adjuntos_relevantes": "qué mandó adjunto y para qué sirve, o ''",
 "resumen_comunicacion": "estado actualizado de la comunicación con el DS en 2-4 oraciones: qué se pidió, qué respondió, qué está pendiente y de quién",
 "pendientes": ["lo que falta, aclarando si es del DS o de O&G"],
 "etapa_sugerida": "código de etapa o null",
 "motivo_etapa": "por qué esa etapa, o ''"
}
Etapa sugerida: solo si el mail da evidencia clara de que el expediente avanzó (ej. confirmó la
fecha de la reunión de bajada → BAJADA_PROGRAMADA). Nunca
sugieras retroceder. No inventes fechas ni datos que no estén en el mail."""


def _json(texto: str) -> dict:
    from ..ai.json_ia import extraer_json
    return extraer_json(texto)


def interpretar(db: Session, msg: EmailMensaje) -> None:
    from ..ai.claude_client import chat
    exp = db.get(Expediente, msg.expediente_id) if msg.expediente_id else None
    previo = db.get(ResumenComunicacion, exp.id) if exp else None
    etapas = "\n".join(f"{c}: {n}" for c, n in ETAPAS)
    usuario = json.dumps({
        "etapas_posibles": etapas,
        "etapa_actual": exp.etapa if exp else None,
        "distribuidor": exp.nombre_distribuidor if exp else None,
        "resumen_previo": previo.resumen if previo else "",
        "mail": {"de": msg.de, "fecha": str(msg.fecha), "asunto": msg.asunto,
                 "cuerpo": (msg.cuerpo or "")[:12000], "adjuntos": [a["nombre"] for a in (msg.adjuntos or [])]},
    }, ensure_ascii=False)
    r = _json(chat(SYSTEM_MAIL, usuario, max_tokens=1500, model=settings.CLAUDE_MODEL_CHEAP))
    sug = r.get("etapa_sugerida")
    if sug not in ETAPA_CODIGOS or (exp and exp.etapa in ETAPA_CODIGOS and
                                    ETAPA_CODIGOS.index(sug) <= ETAPA_CODIGOS.index(exp.etapa)):
        sug = None   # nunca retroceder ni repetir
    msg.ia = {k: r.get(k) for k in ("resumen_mail", "intencion", "fechas", "adjuntos_relevantes")}
    msg.ia["etapa_sugerida"] = sug
    if exp:
        res = previo or ResumenComunicacion(expediente_id=exp.id)
        res.resumen = r.get("resumen_comunicacion") or res.resumen
        res.pendientes = r.get("pendientes") or []
        res.etapa_sugerida = sug
        res.motivo_etapa = r.get("motivo_etapa") if sug else None
        res.ultimo_mensaje_id = msg.id
        res.actualizado = datetime.utcnow()
        db.merge(res)
    db.commit()


# ── Lector en segundo plano ───────────────────────────────────────────────────

_estado_lector = {"activo": False}


def leer_todas() -> int:
    db = SessionLocal()
    total = 0
    try:
        for c in db.query(CasillaMail).filter(CasillaMail.activa == True).all():  # noqa: E712
            try:
                total += leer_casilla(db, c)
                c.ultimo_error = None
            except Exception as e:
                db.rollback()
                c = db.get(CasillaMail, c.id)
                c.ultimo_error = f"{datetime.utcnow():%d/%m %H:%M} {e}"
                print(f"[mail] error leyendo {c.email}: {e}")
            db.commit()
    finally:
        db.close()
    return total


def iniciar_lector() -> None:
    if _estado_lector["activo"] or settings.MAIL_POLL_MINUTES <= 0:
        return
    _estado_lector["activo"] = True

    def bucle():
        time.sleep(20)
        while True:
            try:
                leer_todas()
            except Exception as e:
                print(f"[mail] lector: {e}")
            time.sleep(max(1, settings.MAIL_POLL_MINUTES) * 60)

    threading.Thread(target=bucle, daemon=True, name="lector-mail").start()
