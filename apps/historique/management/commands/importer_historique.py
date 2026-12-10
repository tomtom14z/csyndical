"""Lit l'export .mbox de la messagerie (et un dossier de documents), sans rien publier ni envoyer.

    python manage.py importer_historique export.mbox [--documents /chemin/dossier] [--syndic syndic-exemple.fr]

Ensuite : Menu > Historique à vérifier, pour voir le coût estimé et lancer l'analyse.
"""
from django.core.management.base import BaseCommand

from apps.historique import services
from apps.historique.models import Import


class Command(BaseCommand):
    help = "Prépare l'import de l'historique (mails .mbox et documents)"

    def add_arguments(self, parser):
        parser.add_argument("mbox", nargs="?")
        parser.add_argument("--documents", help="Dossier de documents à importer (PDF, photos, bureautique)")
        parser.add_argument("--syndic", default="", help="Domaine des adresses du syndic, par exemple syndic.fr")

    def handle(self, *args, mbox=None, documents=None, syndic="", **o):
        imp = Import.objects.create(source=mbox or documents or "?")
        if mbox:
            services.lire_mbox(imp.pk, mbox, syndic)
            imp.refresh_from_db()
            self.stdout.write(f"{imp.nb_mails} mails lus, {imp.conversations.count()} conversations.")
        if documents:
            n = services.importer_dossier(imp, documents)
            self.stdout.write(f"{n} documents ajoutés.")
        self.stdout.write(self.style.SUCCESS(f"Coût estimé de l'analyse : {imp.estimation_eur} €. "
                                             "Rien n'est publié avant la validation des membres."))
