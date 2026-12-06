"""Email service package."""

from authglow.services.email.base import EmailProvider, EmailService, EmailTemplateRenderer
from authglow.services.email.console import ConsoleEmailProvider
from authglow.services.email.factory import create_email_provider, register_email_provider
from authglow.services.email.file_storage import FileStorageEmailProvider
from authglow.services.email.mailgun import MailgunEmailProvider
from authglow.services.email.resend import ResendEmailProvider
from authglow.services.email.sendgrid import SendGridEmailProvider
from authglow.services.email.smtp import SMTPEmailProvider

__all__ = [
    "ConsoleEmailProvider",
    "EmailProvider",
    "EmailService",
    "EmailTemplateRenderer",
    "FileStorageEmailProvider",
    "MailgunEmailProvider",
    "ResendEmailProvider",
    "SMTPEmailProvider",
    "SendGridEmailProvider",
    "create_email_provider",
    "register_email_provider",
]
