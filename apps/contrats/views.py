from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.devis.models import Document, Prestataire
from apps.discussions.models import Dossier

from . import services
from .models import Contrat

CHAMPS_TEXTE = ("objet", "revision", "notes")


def _remplir(c, post):
    erreurs = []
    for champ in CHAMPS_TEXTE:
        setattr(c, champ, post.get(champ, "").strip())
    for champ in ("debut", "echeance"):
        setattr(c, champ, post.get(champ) or None)
    for champ, defaut in (("duree_mois", 12), ("preavis_mois", 3)):
        try:
            setattr(c, champ, max(0, int(post.get(champ) or defaut)))
        except ValueError:
            erreurs.append("Les durées s'écrivent en nombre de mois.")
    try:
        montant = post.get("montant_annuel", "").replace(" ", "").replace(",", ".").replace("€", "")
        c.montant_annuel = Decimal(montant) if montant else None
    except InvalidOperation:
        erreurs.append("Le montant n'est pas compris.")
    c.reconduction_tacite = post.get("reconduction_tacite") == "1"
    c.prestataire = Prestataire.objects.filter(pk=post.get("prestataire") or 0).first()
    c.dossier = Dossier.objects.filter(pk=post.get("dossier") or 0).first()
    c.document = Document.objects.filter(pk=post.get("document") or 0).first()
    if not c.objet or not c.echeance:
        erreurs.append("Indiquez au moins de quoi il s'agit et la date de fin de la période en cours.")
    return erreurs


def contrats(request):
    return render(request, "contrats/liste.html", {
        "contrats": Contrat.objects.filter(actif=True).select_related("prestataire"),
        "anciens": Contrat.objects.filter(actif=False)[:20], "aujourd_hui": timezone.localdate()})


def modifier(request, pk=None):
    c = get_object_or_404(Contrat, pk=pk) if pk else Contrat(cree_par=request.user)
    erreurs = []
    if request.method == "POST":
        ancien = c.montant_annuel if pk else None
        ancienne_echeance = c.echeance
        erreurs = _remplir(c, request.POST)
        if not erreurs:
            if str(ancienne_echeance) != str(c.echeance):
                c.alerte_90j = c.alerte_30j = False
            c.save()
            services.enregistrer_prix(c, ancien)
            messages.success(request, "Le contrat est enregistré.")
            return redirect(c)
    return render(request, "contrats/modifier.html", {
        "c": c, "erreurs": erreurs, "prestataires": Prestataire.objects.all(),
        "dossiers": Dossier.objects.filter(archive=False), "documents": Document.objects.filter(nouvelle_version__isnull=True)})


def contrat(request, pk):
    c = get_object_or_404(Contrat.objects.select_related("prestataire", "dossier", "document"), pk=pk)
    if request.method == "POST" and request.POST.get("action") == "arreter":
        c.actif = False
        c.save(update_fields=["actif"])
        messages.success(request, "Le contrat est rangé dans les contrats terminés.")
        return redirect("contrats")
    return render(request, "contrats/contrat.html", {"c": c, "hausse": services.hausse(c),
                                                     "aujourd_hui": timezone.localdate()})
