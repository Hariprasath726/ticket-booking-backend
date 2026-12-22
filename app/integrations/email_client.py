import smtplib
from email.message import EmailMessage

from app.core.config import get_settings


def send_confirmation(email: str, booking_id: str) -> None:
    settings = get_settings()
    message = EmailMessage()
    message["Subject"] = "Your booking is confirmed"
    message["From"] = settings.email_from
    message["To"] = email
    message["Message-ID"] = f"<booking-{booking_id}@ticket-booking.local>"
    message.set_content(f"Your ticket booking {booking_id} is confirmed. Thank you!")
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
        if settings.smtp_starttls:
            smtp.starttls()
        if settings.smtp_username:
            smtp.login(settings.smtp_username, settings.smtp_password)
        smtp.send_message(message)
