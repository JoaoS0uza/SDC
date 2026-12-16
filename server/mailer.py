# ============================================================
#  server/mailer.py
#  Envio de e-mails pelo servidor via Outlook desktop (COM).
#
#  Usado para feedback/suporte: o remetente é a conta do Outlook
#  configurada na MÁQUINA SERVIDORA — o usuário que enviou o
#  feedback não aparece, garantindo anonimato (a menos que ele
#  autorize contato, caso em que o usuário Windows vai no corpo).
# ============================================================

from typing import Optional

# Destinatario fixo dos feedbacks
FEEDBACK_RECIPIENT = "jsouza@snf.com"


class MailerError(Exception):
    """Falha ao enviar e-mail pelo servidor."""


def _send_via_outlook(subject: str, body: str) -> None:
    """Envia e-mail usando o Outlook desktop da máquina servidora.

    Raises:
        MailerError: pywin32 ausente ou Outlook indisponível.
    """
    try:
        import pythoncom  # type: ignore[import-not-found]
        import win32com.client  # type: ignore[import-not-found]
    except ImportError as exc:
        raise MailerError(
            "pywin32 não instalado no servidor (pip install pywin32)."
        ) from exc

    pythoncom.CoInitialize()
    try:
        outlook = win32com.client.Dispatch("Outlook.Application")
        mail = outlook.CreateItem(0)  # 0 = olMailItem
        mail.To = FEEDBACK_RECIPIENT
        mail.Subject = subject
        mail.Body = body
        mail.Send()
    except Exception as exc:
        raise MailerError(f"Falha ao enviar e-mail pelo Outlook: {exc}") from exc
    finally:
        pythoncom.CoUninitialize()


_CATEGORY_LABELS = {
    "elogio": "Elogio",
    "problema": "Comunicar um problema",
    "sugestão": "Sugestão",
    "suporte": "Contatar suporte",
}


def send_feedback(
    category: str,
    message: str,
    allow_contact: bool = False,
    windows_user: Optional[str] = None,
) -> None:
    """Envia feedback/suporte para o responsável, de forma anonima.

    Args:
        category: "elogio", "problema", "sugestão" ou "suporte".
        message: Texto do usuário.
        allow_contact: Se True, inclui o usuário Windows no corpo
            (para retorno). Se False, o e-mail é 100% anônimo.
        windows_user: Login Windows do remetente (usado apenas quando
            allow_contact=True).

    Raises:
        ValueError: Categoria invalida ou mensagem vazia.
        MailerError: Falha no envio.
    """
    label = _CATEGORY_LABELS.get(category)
    if label is None:
        raise ValueError(f"Categoria invalida: {category}")
    message = (message or "").strip()
    if not message:
        raise ValueError("Mensagem vazia.")

    subject = f"[SDC] {label}"

    lines = [
        f"Tipo: {label}",
        "",
        message,
        "",
        "---",
    ]
    if allow_contact and windows_user:
        lines.append(f"Usuário (autorizou contato): {windows_user}")
    else:
        lines.append("Enviado anonimamente via SDC.")

    _send_via_outlook(subject, "\n".join(lines))
