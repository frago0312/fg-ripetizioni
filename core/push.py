"""Invio di notifiche Web Push (PWA) agli utenti iscritti."""
import json
import logging

from django.conf import settings
from django.contrib.auth.models import User

from .models import PushSubscription

logger = logging.getLogger(__name__)


def push_configurato():
    return bool(settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY)


def invia_push(utenti, titolo, corpo, url='/', tag=None, azioni=None):
    """
    Invia una notifica push a tutti i dispositivi iscritti degli utenti indicati.
    `utenti` può essere un User, una lista o un queryset. Non solleva mai eccezioni:
    una notifica persa non deve far fallire la richiesta HTTP.
    `azioni`: bottoni opzionali [{'action', 'title', 'url'}]; toccandoli il service
    worker fa una POST all'url senza aprire l'app.
    """
    if not push_configurato():
        return 0
    try:
        from pywebpush import webpush, WebPushException
    except ImportError:
        logger.warning("pywebpush non installato: notifiche push disattivate.")
        return 0

    if isinstance(utenti, User):
        utenti = [utenti]

    payload = json.dumps({'title': titolo, 'body': corpo, 'url': url, 'tag': tag, 'actions': azioni or []})
    inviate = 0
    for sub in PushSubscription.objects.filter(user__in=utenti):
        try:
            webpush(
                subscription_info={'endpoint': sub.endpoint, 'keys': {'p256dh': sub.p256dh, 'auth': sub.auth}},
                data=payload,
                vapid_private_key=settings.VAPID_PRIVATE_KEY,
                vapid_claims={'sub': f"mailto:{settings.VAPID_ADMIN_EMAIL}"},
                ttl=60 * 60 * 24,
                timeout=5,
            )
            inviate += 1
        except WebPushException as e:
            status = getattr(e.response, 'status_code', None)
            if status in (404, 410):
                # Iscrizione scaduta o revocata dal browser: la rimuovo.
                sub.delete()
            else:
                logger.warning("Errore push verso %s: %s", sub.user.username, e)
        except Exception:
            logger.exception("Errore imprevisto invio push a %s", sub.user.username)
    return inviate


def invia_push_docenti(titolo, corpo, url='/dashboard-docente/', tag=None, azioni=None):
    """Notifica tutti gli utenti staff (il docente)."""
    return invia_push(User.objects.filter(is_staff=True, is_active=True), titolo, corpo, url, tag, azioni)
