"""Gmail SMTP SSL delivery and strict single-recipient validation."""

import os
import re
import smtplib
import ssl
from email.message import EmailMessage

ONE_ADDRESS = re.compile(r"[^@\s,;<>\"]+@[^@\s,;<>\"]+\.[A-Za-z]{2,}")


class MailError(Exception):
    """Raised when recipient validation or SMTP email dispatch fails."""


def setting(name: str) -> str:
    """Read a trimmed environment setting."""
    return os.environ.get(name, "").strip()


def check_address(address: str) -> str:
    """Validate strictly one recipient address so headers cannot inject extra recipients."""
    address = (address or "").strip()
    if not ONE_ADDRESS.fullmatch(address):
        raise MailError(f"'{address}' is not a single e-mail address.")
    return address


def send_email(to: str, subject: str, body: str) -> str:
    """Send one plain-text email over Gmail SMTP SSL and return a factual status note."""
    recipient = check_address(to)
    user, password = (
        setting("GMAIL_ADDRESS"),
        setting("GMAIL_APP_PASSWORD").replace(" ", ""),
    )
    if not user or not password:
        raise MailError("Set GMAIL_ADDRESS and GMAIL_APP_PASSWORD in .env.")

    message = EmailMessage()
    message["From"] = user
    message["To"] = recipient
    message["Subject"] = " ".join(subject.split())
    message.set_content(body)
    try:
        with smtplib.SMTP_SSL(
            "smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=30
        ) as server:
            server.login(user, password)
            server.send_message(message)
    except smtplib.SMTPAuthenticationError:
        raise MailError(
            "Gmail refused the sign-in. Use an app password, not your normal password."
        ) from None
    except (smtplib.SMTPException, OSError) as error:
        raise MailError(
            f"Gmail did not accept the e-mail ({type(error).__name__})."
        ) from None
    return f"Gmail accepted the e-mail for {recipient}."
