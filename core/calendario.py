"""Feed iCalendar (.ics) delle lezioni confermate, per l'iscrizione da Google Calendar, iPhone, Outlook..."""
from datetime import timedelta, timezone as dt_timezone

from django.utils import timezone

from .templatetags.fg_filters import durata_fmt

STORICO_GIORNI = 180  # quante lezioni passate tenere nel calendario


def _escape(testo):
    """Escape dei caratteri speciali nei valori di testo iCalendar (RFC 5545 §3.3.11)."""
    return (str(testo).replace('\\', '\\\\').replace(';', '\\;').replace(',', '\\,')
            .replace('\r\n', '\\n').replace('\n', '\\n'))


def _piega(riga):
    """Spezza le righe oltre i 75 byte come richiesto dallo standard (senza rompere caratteri UTF-8)."""
    out, corrente = [], ''
    for car in riga:
        limite = 75 if not out else 74  # le righe di continuazione iniziano con uno spazio
        if len((corrente + car).encode('utf-8')) > limite:
            out.append(corrente)
            corrente = car
        else:
            corrente += car
    out.append(corrente)
    return '\r\n '.join(out)


def _utc(dt):
    return dt.astimezone(dt_timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def genera_ics(lezioni, url_registro, adesso=None):
    adesso = adesso or timezone.now()
    righe = [
        'BEGIN:VCALENDAR',
        'VERSION:2.0',
        'PRODID:-//FG Ripetizioni//Registro lezioni//IT',
        'CALSCALE:GREGORIAN',
        'METHOD:PUBLISH',
        'X-WR-CALNAME:FG Ripetizioni',
        'X-WR-CALDESC:Lezioni confermate',
        'X-WR-TIMEZONE:Europe/Rome',
        # Frequenza di aggiornamento consigliata: rispettata da Apple, Outlook, Thunderbird
        # (Google Calendar decide da solo).
        'REFRESH-INTERVAL;VALUE=DURATION:PT1H',
        'X-PUBLISHED-TTL:PT1H',
    ]
    for l in lezioni:
        studente = l.studente
        nome = studente.get_full_name() or studente.username
        profilo = getattr(studente, 'profilo', None)

        titolo = f"📚 {nome}" + (f" · {l.materia}" if l.materia else "")
        dettagli = [
            f"Durata: {durata_fmt(l.durata_ore)}",
            f"Luogo: {l.get_luogo_display()}",
            f"Importo: € {l.prezzo} ({'pagata' if l.pagata else 'da pagare'})",
        ]
        if profilo and profilo.telefono:
            dettagli.append(f"Telefono: {profilo.telefono}")
        if profilo and profilo.scuola:
            dettagli.append(f"Scuola: {profilo.scuola}")
        if l.note:
            dettagli.append(f"Note: {l.note}")
        dettagli.append(f"Registro: {url_registro}")

        # A domicilio: come luogo metto l'indirizzo dello studente (così Maps funziona dal calendario)
        if l.luogo not in ('BASE', 'ALTRO') and profilo and profilo.indirizzo:
            luogo = profilo.indirizzo
        else:
            luogo = l.get_luogo_display()

        righe += [
            'BEGIN:VEVENT',
            f'UID:lezione-{l.pk}@fg-ripetizioni',
            f'DTSTAMP:{_utc(adesso)}',
            f'DTSTART:{_utc(l.data_inizio)}',
            f'DTEND:{_utc(l.data_fine)}',
            f'SUMMARY:{_escape(titolo)}',
            f'DESCRIPTION:{_escape(chr(10).join(dettagli))}',
            f'LOCATION:{_escape(luogo)}',
            'STATUS:CONFIRMED',
            'TRANSP:OPAQUE',
            'END:VEVENT',
        ]
    righe.append('END:VCALENDAR')
    return '\r\n'.join(_piega(r) for r in righe) + '\r\n'


def lezioni_per_calendario():
    from .models import Lezione
    inizio = timezone.now() - timedelta(days=STORICO_GIORNI)
    return (Lezione.objects.filter(stato='CONFERMATA', data_inizio__gte=inizio)
            .select_related('studente__profilo').order_by('data_inizio'))
