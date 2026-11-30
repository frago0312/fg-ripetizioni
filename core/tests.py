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
