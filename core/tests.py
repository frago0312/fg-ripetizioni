import base64
import json
from datetime import timedelta
from unittest import mock

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.contrib.auth.models import User
from django.core import mail
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import Lezione, PushSubscription
from .push import invia_push


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode()


def _chiavi_vapid():
    k = ec.generate_private_key(ec.SECP256R1())
    priv = _b64(k.private_numbers().private_value.to_bytes(32, 'big'))
    pub = _b64(k.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))
    return pub, priv


def _subscription_browser():
    """Simula le chiavi che genera un browser vero quando si iscrive."""
    k = ec.generate_private_key(ec.SECP256R1())
    p256dh = _b64(k.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))
    return {'endpoint': 'https://fcm.googleapis.com/fcm/send/abc123', 'keys': {'p256dh': p256dh, 'auth': _b64(b'0123456789abcdef')}}


PUB, PRIV = _chiavi_vapid()


@override_settings(VAPID_PUBLIC_KEY=PUB, VAPID_PRIVATE_KEY=PRIV, VAPID_ADMIN_EMAIL='test@example.com')
class PushTests(TestCase):
    def setUp(self):
        self.studente = User.objects.create_user('mario', 'mario@example.com', 'pw', first_name='Mario')
        self.docente = User.objects.create_user('prof', 'prof@example.com', 'pw', is_staff=True)

    def test_iscrizione_e_disiscrizione(self):
        self.client.force_login(self.studente)
        sub = _subscription_browser()
        r = self.client.post(reverse('push_iscrivi'), json.dumps(sub), content_type='application/json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(PushSubscription.objects.get().user, self.studente)

        # Stesso dispositivo, altro utente: l'iscrizione passa al nuovo utente, niente duplicati
        self.client.force_login(self.docente)
        self.client.post(reverse('push_iscrivi'), json.dumps(sub), content_type='application/json')
        self.assertEqual(PushSubscription.objects.count(), 1)
        self.assertEqual(PushSubscription.objects.get().user, self.docente)

        r = self.client.post(reverse('push_disiscrivi'), json.dumps({'endpoint': sub['endpoint']}), content_type='application/json')
        self.assertEqual(r.status_code, 200)
        self.assertFalse(PushSubscription.objects.exists())

    def test_iscrizione_richiede_login_e_dati_validi(self):
        r = self.client.post(reverse('push_iscrivi'), '{}', content_type='application/json')
        self.assertEqual(r.status_code, 302)
        self.client.force_login(self.studente)
        r = self.client.post(reverse('push_iscrivi'), '{"endpoint": "x"}', content_type='application/json')
        self.assertEqual(r.status_code, 400)
        bad = _subscription_browser() | {'endpoint': 'http://evil.local/'}
        r = self.client.post(reverse('push_iscrivi'), json.dumps(bad), content_type='application/json')
        self.assertEqual(r.status_code, 400)

    def test_invio_cifra_e_firma_davvero(self):
        """Il payload viene davvero cifrato e firmato con VAPID (solo la richiesta HTTP è finta)."""
        sub = _subscription_browser()
        PushSubscription.objects.create(user=self.studente, endpoint=sub['endpoint'], **sub['keys'])
        risposta = mock.Mock(status_code=201, text='')
        with mock.patch('requests.post', return_value=risposta) as post:
            self.assertEqual(invia_push(self.studente, 'Titolo', 'Corpo'), 1)
        headers = post.call_args.kwargs['headers']
        self.assertTrue(headers['Authorization'].startswith('vapid t='))
        self.assertEqual(headers['Content-Encoding'], 'aes128gcm')

    def test_iscrizione_scaduta_viene_rimossa(self):
        sub = _subscription_browser()
        PushSubscription.objects.create(user=self.studente, endpoint=sub['endpoint'], **sub['keys'])
        with mock.patch('requests.post', return_value=mock.Mock(status_code=410, text='gone', reason='Gone')):
            self.assertEqual(invia_push(self.studente, 'T', 'C'), 0)
        self.assertFalse(PushSubscription.objects.exists())

    @override_settings(VAPID_PRIVATE_KEY='')
    def test_senza_chiavi_non_fa_nulla(self):
        with mock.patch('pywebpush.webpush') as wp:
            self.assertEqual(invia_push(self.studente, 'T', 'C'), 0)
        wp.assert_not_called()

    def test_accetta_lezione_notifica_lo_studente(self):
        lezione = Lezione.objects.create(studente=self.studente, data_inizio=timezone.now() + timedelta(days=3))
        self.client.force_login(self.docente)
        with mock.patch('core.views.invia_push') as push:
            self.client.post(reverse('gestisci_lezione', args=[lezione.pk, 'accetta']))
        push.assert_called_once()
        self.assertEqual(push.call_args.args[0], self.studente)

    def test_service_worker_gestisce_push(self):
        r = self.client.get(reverse('service_worker'))
        self.assertContains(r, "addEventListener('push'")
        self.assertContains(r, "notificationclick")

    def test_campanella_visibile_solo_se_loggato(self):
        self.assertNotContains(self.client.get(reverse('login')), 'id="pushToggle"')
        self.client.force_login(self.studente)
        self.assertContains(self.client.get(reverse('dashboard')), 'id="pushToggle"')


class EmailTests(TestCase):
    def test_nuova_richiesta_email(self):
        studente = User.objects.create_user('cosimo', 'cosimo.lunghissimo.indirizzo@example.com', 'pw', first_name='Cosimo')
        studente.profilo.telefono = '+39 333 123 4567'
        studente.profilo.save()
        self.client.force_login(studente)
        lezione = Lezione.objects.create(studente=studente, data_inizio=timezone.now() + timedelta(days=3))
        from .utils import invia_email_custom
        invia_email_custom('Test', ['prof@example.com'], 'nuova_richiesta.html',
                           {'lezione': lezione, 'url_registro': 'https://example.com/dashboard-docente/'})
        html = mail.outbox[0].alternatives[0][0]
        self.assertIn('https://wa.me/393331234567', html)
        self.assertIn('mailto:cosimo.lunghissimo.indirizzo@example.com', html)
        self.assertIn('table-layout: fixed', html)
        self.assertNotIn('padding: 20px; -webkit', html)


class ComandoVapidTests(TestCase):
    def test_genera_chiavi(self):
        from io import StringIO
        out = StringIO()
        call_command('genera_chiavi_vapid', stdout=out)
        self.assertIn('VAPID_PUBLIC_KEY=', out.getvalue())
        self.assertIn('VAPID_PRIVATE_KEY=', out.getvalue())


# ---------------------------------------------------------------------------
# Promemoria, azioni dalla notifica, email, orari e prezzi
# ---------------------------------------------------------------------------
from datetime import datetime, time
from decimal import Decimal
from io import StringIO

from django.core import signing

from .models import Disponibilita, GiornoChiusura, Impostazioni
from .utils import _html_a_testo


def _domani_alle(ora, minuti=0):
    giorno = timezone.localdate() + timedelta(days=1)
    return timezone.make_aware(datetime.combine(giorno, time(ora, minuti)))


@override_settings(VAPID_PUBLIC_KEY=PUB, VAPID_PRIVATE_KEY=PRIV, VAPID_ADMIN_EMAIL='test@example.com')
class PromemoriaTests(TestCase):
    def setUp(self):
        self.studente = User.objects.create_user('anna', 'anna@example.com', 'pw', first_name='Anna')
        self.docente = User.objects.create_user('prof', 'prof@example.com', 'pw', is_staff=True)

    def _lancia(self):
        with mock.patch('core.management.commands.invia_promemoria.invia_push') as push, \
                mock.patch('core.management.commands.invia_promemoria.invia_push_docenti') as push_doc:
            call_command('invia_promemoria', stdout=StringIO())
        return push, push_doc

    def test_promemoria_solo_lezioni_confermate_di_domani(self):
        ok = Lezione.objects.create(studente=self.studente, data_inizio=_domani_alle(16, 30), stato='CONFERMATA')
        Lezione.objects.create(studente=self.studente, data_inizio=_domani_alle(18), stato='RICHIESTA')
        Lezione.objects.create(studente=self.studente, data_inizio=_domani_alle(10) + timedelta(days=1), stato='CONFERMATA')

        push, push_doc = self._lancia()

        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('16:30', mail.outbox[0].subject)
        self.assertEqual(mail.outbox[0].to, ['anna@example.com'])
        push.assert_called_once()
        push_doc.assert_called_once()
        self.assertIn('Domani hai 1 lezione', push_doc.call_args.args[0])
        ok.refresh_from_db()
        self.assertTrue(ok.promemoria_inviato)

    def test_rilanciarlo_non_manda_doppioni(self):
        Lezione.objects.create(studente=self.studente, data_inizio=_domani_alle(16), stato='CONFERMATA')
        self._lancia()
        push, push_doc = self._lancia()
        self.assertEqual(len(mail.outbox), 1)
        push.assert_not_called()
        push_doc.assert_not_called()

    def test_dry_run_non_invia(self):
        lezione = Lezione.objects.create(studente=self.studente, data_inizio=_domani_alle(16), stato='CONFERMATA')
        call_command('invia_promemoria', '--dry-run', stdout=StringIO())
        self.assertEqual(len(mail.outbox), 0)
        lezione.refresh_from_db()
        self.assertFalse(lezione.promemoria_inviato)

    def test_email_promemoria_ha_link_calendar(self):
        Lezione.objects.create(studente=self.studente, data_inizio=_domani_alle(16), stato='CONFERMATA')
        self._lancia()
        self.assertIn('calendar.google.com', mail.outbox[0].alternatives[0][0])


@override_settings(VAPID_PUBLIC_KEY=PUB, VAPID_PRIVATE_KEY=PRIV, VAPID_ADMIN_EMAIL='test@example.com')
class AzioneNotificaTests(TestCase):
    def setUp(self):
        self.studente = User.objects.create_user('luca', 'luca@example.com', 'pw', first_name='Luca')
        self.docente = User.objects.create_user('prof', 'prof@example.com', 'pw', is_staff=True)
        self.lezione = Lezione.objects.create(studente=self.studente, data_inizio=timezone.now() + timedelta(days=3))

    def _url(self, azione='accetta', pk=None):
        token = signing.dumps({'l': pk or self.lezione.pk, 'a': azione}, salt='push-azione')
        return reverse('push_azione', args=[token])

    def test_accetta_dalla_notifica(self):
        self.client.force_login(self.docente)
        with mock.patch('core.views.invia_push'):
            r = self.client.post(self._url())
        self.assertTrue(r.json()['ok'])
        self.lezione.refresh_from_db()
        self.assertEqual(self.lezione.stato, 'CONFERMATA')
        self.assertEqual(len(mail.outbox), 1)

        # Secondo tocco (o click dal sito): niente seconda email
        with mock.patch('core.views.invia_push'):
            r = self.client.post(self._url())
        self.assertFalse(r.json()['ok'])
        self.assertEqual(len(mail.outbox), 1)

    def test_serve_essere_docente(self):
        r = self.client.post(self._url())
        self.assertEqual(r.status_code, 403)
        self.client.force_login(self.studente)
        r = self.client.post(self._url())
        self.assertEqual(r.status_code, 403)
        self.lezione.refresh_from_db()
        self.assertEqual(self.lezione.stato, 'RICHIESTA')

    def test_token_manomesso_rifiutato(self):
        self.client.force_login(self.docente)
        r = self.client.post(reverse('push_azione', args=['falso:token']))
        self.assertEqual(r.status_code, 400)

    def test_nuova_richiesta_manda_push_con_bottone(self):
        Disponibilita.objects.create(giorno=(timezone.localdate() + timedelta(days=2)).weekday(),
                                     ora_inizio=time(9), ora_fine=time(20))
        self.client.force_login(self.studente)
        giorno = timezone.localdate() + timedelta(days=2)
        with mock.patch('core.views.invia_push_docenti') as push_doc:
            self.client.post(reverse('prenota'), {
                'data': giorno.isoformat(), 'ora': '15:00', 'durata_ore': '1.0', 'luogo': 'BASE',
            })
        push_doc.assert_called_once()
        azioni = push_doc.call_args.kwargs['azioni']
        self.assertEqual(azioni[0]['action'], 'accetta')
        self.assertIn('/push/azione/', azioni[0]['url'])

    def test_errore_email_segnalato_al_docente(self):
        self.client.force_login(self.docente)
        with mock.patch('core.views.invia_email_custom', side_effect=OSError('smtp giù')), \
                mock.patch('core.views.invia_push'):
            r = self.client.post(reverse('gestisci_lezione', args=[self.lezione.pk, 'accetta']), follow=True)
        self.assertContains(r, "non è partita")
        self.lezione.refresh_from_db()
        self.assertEqual(self.lezione.stato, 'CONFERMATA')


class TestoEmailTests(TestCase):
    def test_versione_testuale_pulita(self):
        html = ('<html><head><style>.x{color:red}</style></head><body><table><tr><td>Data</td>'
                '<td>Lunedì</td></tr></table><a href="https://example.com/x">Apri</a></body></html>')
        testo = _html_a_testo(html)
        self.assertNotIn('color', testo)
        self.assertIn('Data Lunedì', testo)
        self.assertIn('Apri (https://example.com/x)', testo)


class OrariEPrezziTests(TestCase):
    def setUp(self):
        self.studente = User.objects.create_user('sara', 'sara@example.com', 'pw')
        self.client.force_login(self.studente)
        self.giorno = timezone.localdate() + timedelta(days=7)
        Disponibilita.objects.create(giorno=self.giorno.weekday(), ora_inizio=time(15), ora_fine=time(17))

    def _orari(self, giorno=None):
        r = self.client.get(reverse('get_orari'), {'data': (giorno or self.giorno).isoformat()})
        return r.content.decode()

    def test_slot_ogni_15_minuti(self):
        html = self._orari()
        self.assertIn("value='15:00'", html)
        self.assertIn("value='16:45'", html)
        self.assertNotIn("value='17:00'", html)

    def test_slot_occupati_esclusi(self):
        inizio = timezone.make_aware(datetime.combine(self.giorno, time(15, 30)))
        Lezione.objects.create(studente=self.studente, data_inizio=inizio, durata_ore=Decimal('1.0'), stato='CONFERMATA')
        html = self._orari()
        self.assertIn("value='15:15'", html)
        self.assertNotIn("value='15:30'", html)
        self.assertNotIn("value='16:15'", html)
        self.assertIn("value='16:30'", html)

    def test_lezioni_rifiutate_non_occupano(self):
        inizio = timezone.make_aware(datetime.combine(self.giorno, time(15)))
        Lezione.objects.create(studente=self.studente, data_inizio=inizio, stato='RIFIUTATA')
        self.assertIn("value='15:00'", self._orari())

    def test_giorno_di_chiusura(self):
        GiornoChiusura.objects.create(data_inizio=self.giorno, motivo='Ferie')
        self.assertIn('Ferie', self._orari())

    def test_mezzanotte_come_fine_giornata(self):
        Disponibilita.objects.filter(giorno=self.giorno.weekday()).update(ora_inizio=time(22), ora_fine=time(0))
        html = self._orari()
        self.assertIn("value='23:45'", html)

    def test_prezzo_tariffa_globale_piu_trasferta(self):
        Impostazioni.objects.create(tariffa_base=Decimal('15.00'))
        lezione = Lezione.objects.create(studente=self.studente, data_inizio=timezone.now() + timedelta(days=2),
                                         durata_ore=Decimal('1.5'), luogo='FASCIA_30')
        self.assertEqual(lezione.prezzo, Decimal('30.50'))  # 15 * 1.5 + 8

    def test_tariffa_specifica_vince(self):
        Impostazioni.objects.create(tariffa_base=Decimal('15.00'))
        self.studente.profilo.tariffa_specifica = Decimal('12.00')
        self.studente.profilo.save()
        lezione = Lezione.objects.create(studente=self.studente, data_inizio=timezone.now() + timedelta(days=2),
                                         durata_ore=Decimal('2.0'), luogo='RUFINA')
        self.assertEqual(lezione.prezzo, Decimal('26.00'))  # 12 * 2 + 2

    def test_prenotazione_sovrapposta_rifiutata(self):
        inizio = timezone.make_aware(datetime.combine(self.giorno, time(15, 30)))
        Lezione.objects.create(studente=self.studente, data_inizio=inizio, stato='CONFERMATA')
        r = self.client.post(reverse('prenota'), {
            'data': self.giorno.isoformat(), 'ora': '15:00', 'durata_ore': '1.0', 'luogo': 'BASE',
        })
        self.assertContains(r, 'già occupato')
        self.assertContains(r, '15:30')  # ora locale, non UTC
        self.assertEqual(Lezione.objects.count(), 1)


# ---------------------------------------------------------------------------
# Calendario sincronizzato (.ics)
# ---------------------------------------------------------------------------
from datetime import timezone as dt_timezone
from .calendario import genera_ics


class CalendarioTests(TestCase):
    def setUp(self):
        self.docente = User.objects.create_user('prof', 'prof@example.com', 'pw', is_staff=True)
        self.studente = User.objects.create_user('giulia', 'g@example.com', 'pw', first_name='Giulia', last_name='Rossi')
        self.studente.profilo.indirizzo = 'Via Roma 1, Pontassieve'
        self.studente.profilo.telefono = '+39 333 000 1111'
        self.studente.profilo.save()
        self.config = Impostazioni.corrente()
        self.token = self.config.rigenera_token_calendario()
        inizio = timezone.make_aware(datetime.combine(timezone.localdate() + timedelta(days=2), time(16, 30)))
        self.confermata = Lezione.objects.create(
            studente=self.studente, data_inizio=inizio, durata_ore=Decimal('1.5'), stato='CONFERMATA',
            luogo='FASCIA_30', materia='Matematica, Fisica', note='Verifica; ripasso\nlimiti')
        self.in_attesa = Lezione.objects.create(studente=self.studente, data_inizio=inizio + timedelta(days=1))
        self.rifiutata = Lezione.objects.create(studente=self.studente, data_inizio=inizio + timedelta(days=2), stato='RIFIUTATA')

    def _feed(self, token=None):
        return self.client.get(reverse('calendario_ics', args=[token or self.token]))

    def test_feed_solo_lezioni_confermate(self):
        r = self._feed()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['Content-Type'], 'text/calendar; charset=utf-8')
        ics = r.content.decode()
        self.assertEqual(ics.count('BEGIN:VEVENT'), 1)
        self.assertIn(f'UID:lezione-{self.confermata.pk}@fg-ripetizioni', ics)
        self.assertNotIn(f'lezione-{self.in_attesa.pk}@', ics)
        self.assertNotIn(f'lezione-{self.rifiutata.pk}@', ics)

    def test_contenuto_evento(self):
        ics = self._feed().content.decode().replace('\r\n ', '')  # "srotola" le righe piegate
        self.assertIn('SUMMARY:📚 Giulia Rossi · Matematica\\, Fisica', ics)
        self.assertIn('LOCATION:Via Roma 1\\, Pontassieve', ics)  # a domicilio: indirizzo dello studente
        self.assertIn('Note: Verifica\\; ripasso\\nlimiti', ics)
        inizio_utc = self.confermata.data_inizio.astimezone(dt_timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        self.assertIn(f'DTSTART:{inizio_utc}', ics)
        self.assertIn('REFRESH-INTERVAL;VALUE=DURATION:PT1H', ics)

    def test_righe_conformi(self):
        ics = self._feed().content.decode()
        self.assertTrue(ics.endswith('\r\n'))
        for riga in ics.split('\r\n'):
            self.assertLessEqual(len(riga.encode('utf-8')), 75)

    def test_token_sbagliato_404(self):
        self.assertEqual(self._feed('token-a-caso').status_code, 404)

    def test_rigenera_invalida_il_vecchio_link(self):
        self.client.force_login(self.docente)
        self.client.post(reverse('rigenera_calendario'))
        self.assertEqual(self._feed().status_code, 404)
        self.config.refresh_from_db()
        self.assertEqual(self._feed(self.config.calendario_token).status_code, 200)

    def test_rigenera_solo_docente(self):
        self.client.force_login(self.studente)
        self.client.post(reverse('rigenera_calendario'))
        self.assertEqual(self._feed().status_code, 200)

    def test_pannello_nel_registro(self):
        self.client.force_login(self.docente)
        r = self.client.get(reverse('dashboard_docente'))
        self.assertContains(r, self.token)
        self.assertContains(r, 'webcal://')
        self.assertContains(r, 'calendar.google.com/calendar/render?cid=webcal')

    def test_lezione_annullata_sparisce_dal_feed(self):
        Lezione.objects.filter(pk=self.confermata.pk).update(stato='CANCELLATA')
        self.assertNotIn('BEGIN:VEVENT', self._feed().content.decode())


# ---------------------------------------------------------------------------
# Modifica di importo e durata dal Registro
# ---------------------------------------------------------------------------
class ModificaLezioneTests(TestCase):
    def setUp(self):
        self.docente = User.objects.create_user('prof', 'prof@example.com', 'pw', is_staff=True)
        self.studente = User.objects.create_user('marco', 'm@example.com', 'pw', first_name='Marco')
        self.studente.profilo.tariffa_specifica = Decimal('10.00')
        self.studente.profilo.save()
        inizio = timezone.now() - timedelta(hours=3)
        self.lezione = Lezione.objects.create(studente=self.studente, data_inizio=inizio,
                                              durata_ore=Decimal('2.0'), stato='CONFERMATA')
        self.url = reverse('modifica_lezione', args=[self.lezione.pk])

    def _post(self, **dati):
        base = {'durata_ore': '2.0', 'prezzo': '20.00', 'nota_modifica': ''}
        base.update(dati)
        return self.client.post(self.url, base, follow=True)

    def test_prezzo_iniziale_da_listino(self):
        self.assertEqual(self.lezione.prezzo, Decimal('20.00'))

    def test_cambio_durata_e_importo(self):
        self.client.force_login(self.docente)
        r = self._post(durata_ore='1.5', prezzo='15', nota_modifica='Arrivato 30 min dopo')
        self.lezione.refresh_from_db()
        self.assertEqual(self.lezione.durata_ore, Decimal('1.5'))
        self.assertEqual(self.lezione.prezzo, Decimal('15.00'))
        self.assertEqual(self.lezione.nota_modifica, 'Arrivato 30 min dopo')
        self.assertContains(r, '€ 20.00 → € 15.00')
        self.assertContains(r, 'Arrivato 30 min dopo')  # nota visibile nello storico

    def test_importo_libero_non_ricalcolato(self):
        """L'importo scritto a mano vince sul listino, anche cambiando la durata."""
        self.client.force_login(self.docente)
        self._post(durata_ore='1.5', prezzo='12.00')
        self.lezione.refresh_from_db()
        self.assertEqual(self.lezione.prezzo, Decimal('12.00'))
        self.lezione.save()  # un salvataggio successivo non deve ricalcolare
        self.lezione.refresh_from_db()
        self.assertEqual(self.lezione.prezzo, Decimal('12.00'))

    def test_valori_non_validi(self):
        self.client.force_login(self.docente)
        r = self._post(prezzo='-5')
        self.assertContains(r, 'non può essere negativo')
        r = self._post(durata_ore='1.3')
        self.assertContains(r, "mezz&#x27;ore")
        self.lezione.refresh_from_db()
        self.assertEqual(self.lezione.prezzo, Decimal('20.00'))
        self.assertEqual(self.lezione.durata_ore, Decimal('2.0'))

    def test_durata_vecchia_non_standard_non_blocca(self):
        Lezione.objects.filter(pk=self.lezione.pk).update(durata_ore=Decimal('1.3'))
        self.client.force_login(self.docente)
        self._post(durata_ore='1.3', prezzo='11.00')
        self.lezione.refresh_from_db()
        self.assertEqual(self.lezione.prezzo, Decimal('11.00'))

    def test_allungare_non_deve_accavallare(self):
        Lezione.objects.create(studente=self.studente, data_inizio=self.lezione.data_inizio + timedelta(hours=2, minutes=30),
                               stato='CONFERMATA')
        self.client.force_login(self.docente)
        r = self._post(durata_ore='3.0', prezzo='30.00')
        self.assertContains(r, 'si accavalla')
        self.lezione.refresh_from_db()
        self.assertEqual(self.lezione.durata_ore, Decimal('2.0'))

    def test_solo_docente(self):
        self.client.force_login(self.studente)
        self._post(prezzo='1.00')
        self.lezione.refresh_from_db()
        self.assertEqual(self.lezione.prezzo, Decimal('20.00'))

    def test_torna_alla_pagina_con_filtri(self):
        self.client.force_login(self.docente)
        nxt = reverse('dashboard_docente') + f'?studente={self.studente.pk}'
        r = self.client.post(self.url, {'durata_ore': '2.0', 'prezzo': '18.00', 'next': nxt})
        self.assertEqual(r['Location'], nxt)
        r = self.client.post(self.url, {'durata_ore': '2.0', 'prezzo': '18.00', 'next': 'https://evil.example.com/'})
        self.assertEqual(r['Location'], reverse('dashboard_docente'))

    def test_dati_per_la_finestra_senza_virgole(self):
        """I numeri negli attributi data-* devono usare il punto, non la virgola italiana."""
        self.client.force_login(self.docente)
        r = self.client.get(reverse('dashboard_docente'))
        self.assertContains(r, 'data-prezzo="20.00"')
        self.assertContains(r, 'data-durata="2.0"')
        self.assertContains(r, 'data-tariffa="10.00"')
