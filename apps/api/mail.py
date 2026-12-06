"""Explicitly configured SMTP delivery; no document content is included."""
import os
import smtplib
import ssl
from email.message import EmailMessage

def configured():
    return bool(os.environ.get('SMTP_HOST') and os.environ.get('MAIL_FROM') and os.environ.get('PUBLIC_APP_URL'))

def send_account_email(email, purpose, token):
    if not configured():raise RuntimeError('Email delivery is not configured')
    route='verify' if purpose=='verify' else 'recover'
    url=os.environ['PUBLIC_APP_URL'].rstrip('/')+'/'+route+'#token='+token
    message=EmailMessage()
    message['From']=os.environ['MAIL_FROM']
    message['To']=email
    message['Subject']='Verify your DocuPilot email' if purpose=='verify' else 'Reset your DocuPilot password'
    message.set_content(f'Use this link to {"verify your email" if purpose=="verify" else "reset your password"}:\n\n{url}\n\nThis link expires in 30 minutes and can be used once. If you did not request this, ignore this message.')
    with smtplib.SMTP(os.environ['SMTP_HOST'],int(os.environ.get('SMTP_PORT','587')),timeout=10) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        if os.environ.get('SMTP_USERNAME'):smtp.login(os.environ['SMTP_USERNAME'],os.environ.get('SMTP_PASSWORD',''))
        smtp.send_message(message)
