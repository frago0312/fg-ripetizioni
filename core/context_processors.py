from django.conf import settings


def push(request):
    """Espone ai template la chiave pubblica VAPID per l'iscrizione alle notifiche push."""
    return {'VAPID_PUBLIC_KEY': settings.VAPID_PUBLIC_KEY}
