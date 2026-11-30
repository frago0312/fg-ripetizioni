import logging
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from core.models import Lezione
from core.push import invia_push, invia_push_docenti
from core.utils import invia_email_custom

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = (
        "Invia il promemoria (email + push) agli studenti con una lezione confermata domani "
        "e un riepilogo della giornata al docente. Da eseguire una volta al giorno "
        "(es. attività pianificata di PythonAnywhere). Rilanciarlo non manda doppioni."
    )

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help="Mostra cosa invierebbe senza inviare nulla")

    def handle(self, *args, dry_run=False, **options):
        domani = timezone.localdate() + timedelta(days=1)
        lezioni = list(
            Lezione.objects.filter(stato='CONFERMATA', data_inizio__date=domani)
            .select_related('studente__profilo')
            .order_by('data_inizio')
        )
        da_avvisare = [l for l in lezioni if not l.promemoria_inviato]

        for lezione in da_avvisare:
            ora = timezone.localtime(lezione.data_inizio).strftime('%H:%M')
            nome = lezione.studente.get_full_name() or lezione.studente.username
            if dry_run:
                self.stdout.write(f"[dry-run] promemoria a {nome} per le {ora}")
                continue

            if lezione.studente.email:
                try:
                    invia_email_custom(
                        soggetto=f"⏰ Promemoria: lezione domani alle {ora}",
                        destinatari=[lezione.studente.email],
                        template_name='promemoria_lezione.html',
                        context={'lezione': lezione, 'link_calendar': lezione.get_google_calendar_url()},
                    )
                except Exception:
                    logger.exception("Errore invio promemoria email per lezione %s", lezione.pk)
            invia_push(
                lezione.studente,
                "⏰ Domani c'è lezione",
                f"Alle {ora} ({lezione.durata_ore}h)" + (f" · {lezione.materia}" if lezione.materia else ""),
                url='/dashboard/',
                tag=f"promemoria-{lezione.pk}",
            )
            lezione.promemoria_inviato = True
            lezione.save(update_fields=['promemoria_inviato'])
            self.stdout.write(f"Promemoria inviato a {nome} ({ora})")

        # Riepilogo per il docente, solo la prima volta che il comando trova lezioni nuove per domani
        if lezioni and da_avvisare and not dry_run:
            elenco = ", ".join(
                f"{timezone.localtime(l.data_inizio):%H:%M} {l.studente.first_name or l.studente.username}"
                for l in lezioni
            )
            n = len(lezioni)
            invia_push_docenti(
                f"📚 Domani hai {n} lezion{'e' if n == 1 else 'i'}",
                elenco,
                tag='riepilogo-domani',
            )

        if not da_avvisare:
            self.stdout.write("Nessun nuovo promemoria da inviare.")
