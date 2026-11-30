import base64

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.core.management.base import BaseCommand


def _b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode()


class Command(BaseCommand):
    help = "Genera una coppia di chiavi VAPID per le notifiche push. Copia l'output nel file .env."

    def handle(self, *args, **options):
        chiave = ec.generate_private_key(ec.SECP256R1())
        privata = chiave.private_numbers().private_value.to_bytes(32, 'big')
        pubblica = chiave.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )
        self.stdout.write("# Da aggiungere al file .env (genera le chiavi UNA volta sola:")
        self.stdout.write("# cambiarle invalida tutte le iscrizioni esistenti)")
        self.stdout.write(f"VAPID_PUBLIC_KEY={_b64url(pubblica)}")
        self.stdout.write(f"VAPID_PRIVATE_KEY={_b64url(privata)}")
