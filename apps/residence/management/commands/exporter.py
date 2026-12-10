"""Export complet (données + fichiers) dans une seule archive .zip, à garder hors du serveur.

    python manage.py exporter /chemin/export-cs.zip
"""
import io
import zipfile
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils import timezone


class Command(BaseCommand):
    help = "Exporte toutes les données et les fichiers joints dans une archive .zip"

    def add_arguments(self, parser):
        parser.add_argument("archive", nargs="?", default=f"export-cs-{timezone.localdate():%Y-%m-%d}.zip")

    def handle(self, *args, archive, **o):
        donnees = io.StringIO()
        call_command("dumpdata", "--natural-foreign", "--indent", "1", "--exclude", "contenttypes",
                     "--exclude", "auth.permission", "--exclude", "sessions", "--exclude", "django_q", stdout=donnees)
        media = Path(settings.MEDIA_ROOT)
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("donnees.json", donnees.getvalue())
            z.writestr("LISEZ-MOI.txt", "donnees.json : toutes les données (à recharger avec « manage.py loaddata »).\n"
                                        "fichiers/ : pièces jointes, devis, documents, photos.\n")
            if media.exists():
                for f in media.rglob("*"):
                    if f.is_file():
                        z.write(f, Path("fichiers") / f.relative_to(media))
        self.stdout.write(self.style.SUCCESS(f"Export écrit dans {archive}"))
