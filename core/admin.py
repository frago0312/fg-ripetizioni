import logging

from django.contrib import admin, messages
from django.conf import settings
from django.utils import timezone
from .models import Lezione, Disponibilita, Profilo, GiornoChiusura, Impostazioni, PushSubscription
from .push import invia_push
from .utils import invia_email_custom

logger = logging.getLogger(__name__)


@admin.register(Impostazioni)
class ImpostazioniAdmin(admin.ModelAdmin):
    list_display = ('tariffa_base',)


@admin.register(Disponibilita)
class DisponibilitaAdmin(admin.ModelAdmin):
    list_display = ('get_giorno_display', 'ora_inizio', 'ora_fine')
    ordering = ('giorno', 'ora_inizio')


@admin.register(Profilo)
class ProfiloAdmin(admin.ModelAdmin):
    list_display = ('user', 'tariffa_specifica', 'telefono', 'scuola')
    list_editable = ('tariffa_specifica',)
    search_fields = ('user__username', 'user__first_name', 'user__last_name', 'telefono')


@admin.register(GiornoChiusura)
class GiornoChiusuraAdmin(admin.ModelAdmin):
    list_display = ('data_inizio', 'data_fine', 'motivo')
    ordering = ('-data_inizio',)


@admin.register(Lezione)
class LezioneAdmin(admin.ModelAdmin):
    list_display = ('id', 'studente', 'data_inizio', 'luogo', 'prezzo', 'stato', 'pagata', 'promemoria_inviato')

    list_display_links = ('id', 'data_inizio')

    list_filter = ('stato', 'pagata', 'data_inizio')

    list_editable = ('studente', 'stato', 'pagata')

    search_fields = ('studente__username', 'studente__first_name', 'studente__last_name', 'nota_modifica')

    def save_model(self, request, obj, form, change):
        if change:
            # Recupero l'istanza vecchia per confrontare lo stato (Old vs New)
            try:
                old_obj = Lezione.objects.get(pk=obj.pk)
            except Lezione.DoesNotExist:
                old_obj = None

            if old_obj and (obj.durata_ore != old_obj.durata_ore or obj.luogo != old_obj.luogo) \
                    and obj.prezzo == old_obj.prezzo:
                # Durata/luogo cambiati ma il prezzo non è stato toccato a mano -> ricalcolo
                obj.prezzo = obj._calcola_prezzo()

            if old_obj and obj.data_inizio != old_obj.data_inizio:
                # Lezione spostata: il promemoria va rimandato per la nuova data
                obj.promemoria_inviato = False

            if old_obj and old_obj.stato != obj.stato and obj.stato in ('CONFERMATA', 'RIFIUTATA'):
                quando = timezone.localtime(obj.data_inizio).strftime('%d/%m alle %H:%M')
                if obj.stato == 'CONFERMATA':
                    email = dict(soggetto='✅ Lezione Confermata - FG Ripetizioni',
                                 template_name='conferma_lezione.html',
                                 context={'lezione': obj, 'link_calendar': obj.get_google_calendar_url()})
                    invia_push(obj.studente, "✅ Lezione confermata", quando,
                               url='/dashboard/', tag=f"lezione-{obj.pk}")
                else:
                    email = dict(soggetto='❌ Lezione Rifiutata - FG Ripetizioni',
                                 template_name='rifiuto_lezione.html',
                                 context={'lezione': obj})
                    invia_push(obj.studente, "Lezione non confermata", quando,
                               url='/prenota/', tag=f"lezione-{obj.pk}")
                if obj.studente.email:
                    try:
                        invia_email_custom(destinatari=[obj.studente.email], **email)
                    except Exception:
                        logger.exception("Errore invio email da admin per lezione %s", obj.pk)
                        self.message_user(request, "Salvato, ma l'email allo studente non è partita.",
                                          level=messages.WARNING)

        super().save_model(request, obj, form, change)


@admin.register(PushSubscription)
class PushSubscriptionAdmin(admin.ModelAdmin):
    list_display = ('user', 'user_agent', 'creata_il')
    search_fields = ('user__username',)
    readonly_fields = ('endpoint', 'p256dh', 'auth', 'user_agent', 'creata_il')
