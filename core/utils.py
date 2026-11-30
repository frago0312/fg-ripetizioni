import re

from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.utils.html import strip_tags
from django.conf import settings


def _html_a_testo(html):
    """Versione testuale leggibile dell'email (righe pulite, niente spazi a vuoto)."""
    html = re.sub(r'(?is)<(head|style|script)\b.*?</\1>', '', html)
    html = re.sub(r'(?i)<a\s[^>]*href="(https?://[^"]+)"[^>]*>(.*?)</a>', r'\2 (\1)', html)
    html = re.sub(r'(?i)<br\s*/?>|</(p|div|tr|h[1-6]|table)>', '\n', html)
    html = re.sub(r'(?i)</td>', ' ', html)
    righe = (re.sub(r'\s+', ' ', riga).strip() for riga in strip_tags(html).splitlines())
    testo = '\n'.join(righe)
    return re.sub(r'\n{3,}', '\n\n', testo).strip()


def invia_email_custom(soggetto, destinatari, template_name, context):
    """
    Wrapper per inviare mail HTML + Plain Text in modo pulito.
    Solleva un'eccezione se l'invio fallisce: chi chiama decide come gestirla
    (di solito log + avviso al docente, senza bloccare l'operazione).
    """
    html_content = render_to_string(f'emails/{template_name}', context)
    text_content = _html_a_testo(html_content)  # La versione testuale è fondamentale per non finire nello spam

    msg = EmailMultiAlternatives(
        subject=soggetto,
        body=text_content,
        from_email=settings.DEFAULT_FROM_EMAIL,
        # Comodità: accetto sia una lista ['a@b.it'] che una stringa singola 'a@b.it'
        to=destinatari if isinstance(destinatari, list) else [destinatari]
    )

    msg.attach_alternative(html_content, "text/html")
    msg.send()
