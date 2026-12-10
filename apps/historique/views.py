import tempfile
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django_q.tasks import async_task

from apps.devis.models import Document
from apps.discussions.models import Dossier
from apps.votes.services import RegleNonRespectee

from . import services
from .models import Element, Import, Lot, PieceImportee


def accueil(request):
    imp = Import.objects.first()
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action in ("mbox", "analyser") and not request.user.est_admin_technique:
                raise RegleNonRespectee("Seul un administrateur peut faire cette étape.")
            if action == "mbox":
                f = request.FILES.get("fichier")
                if not f:
                    raise RegleNonRespectee("Choisissez le fichier exporté depuis la messagerie (.mbox).")
                dossier = Path(settings.MEDIA_ROOT) / "historique-tmp"  # partagé avec la file de tâches
                dossier.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(suffix=".mbox", delete=False, dir=dossier) as tmp:
                    for morceau in f.chunks():
                        tmp.write(morceau)
                nouveau = Import.objects.create(source=f.name[:250], lance_par=request.user)
                async_task(services.lire_mbox, nouveau.pk, tmp.name, effacer=True)
                messages.success(request, "Le fichier est reçu. La lecture prend quelques minutes : revenez plus tard.")
            elif action == "analyser" and imp:
                try:
                    budget = Decimal(request.POST.get("budget", "").replace(",", ".")) if request.POST.get("budget") else None
                except InvalidOperation:
                    budget = None
                services.lancer_analyse(imp, request.user, budget)
                messages.success(request, "L'assistant trie et résume les échanges. Cela peut prendre un moment.")
            elif action == "soumettre":
                lots = list(Lot.objects.filter(pk__in=request.POST.getlist("lots")))
                services.soumettre(lots, request.user)
                messages.success(request, "Les membres ont 72 h pour donner leur accord. Rien n'est publié avant.")
        except RegleNonRespectee as e:
            messages.error(request, str(e))
        return redirect("historique")
    lots = imp.lots.all() if imp else Lot.objects.none()
    return render(request, "historique/accueil.html", {
        "imp": imp, "lots": lots, "a_verifier": [l for l in lots if l.statut == Lot.A_VERIFIER],
        "depense": services.depense(imp) if imp else 0,
        "nb_conversations": imp.conversations.count() if imp else 0,
        "nb_ecartees": imp.conversations.filter(ecartee=True).count() if imp else 0,
        "nb_pieces": PieceImportee.objects.filter(statut="a_ranger").count()})


def lot(request, pk):
    l = get_object_or_404(Lot.objects.select_related("origine", "dossier"), pk=pk)
    if request.method == "POST":
        action = request.POST.get("action")
        if l.statut != Lot.A_VERIFIER:
            messages.error(request, "Ce dossier n'est plus modifiable.")
        elif action == "enregistrer":
            l.titre = request.POST.get("titre", l.titre).strip()[:120] or l.titre
            l.dossier = Dossier.objects.filter(pk=request.POST.get("dossier") or 0).first()
            l.synthese = request.POST.get("synthese", l.synthese).strip()
            l.save(update_fields=["titre", "dossier", "synthese"])
            messages.success(request, "C'est enregistré.")
        elif action == "element":
            e = get_object_or_404(Element, pk=request.POST.get("element"), lot=l)
            e.garde = not e.garde
            e.save(update_fields=["garde"])
        elif action == "ecarter":
            services.ecarter(l, request.user)
            messages.success(request, "Ce dossier ne sera pas publié. Le texte des mails est effacé.")
            return redirect("historique")
        return redirect(l)
    return render(request, "historique/lot.html", {
        "l": l, "dossiers": Dossier.objects.filter(archive=False).exclude(titre="Conseil syndical"),
        "decisions": l.elements.filter(type=Element.DECISION), "questions": l.elements.filter(type=Element.QUESTION),
        "sujets": l.elements.filter(type=Element.SUJET), "conversations": l.conversations.filter(ecartee=False),
        "pieces": l.pieces.filter(statut="a_ranger")})


def pieces(request):
    if request.method == "POST":
        p = get_object_or_404(PieceImportee, pk=request.POST.get("piece"), statut="a_ranger")
        if request.POST.get("action") == "ranger":
            services.ranger_piece(p, request.user, request.POST.get("titre", "").strip(),
                                  request.POST.get("categorie"),
                                  Dossier.objects.filter(pk=request.POST.get("dossier") or 0).first())
            messages.success(request, "Rangé dans la bibliothèque (marqué « importé »).")
        else:
            services.ecarter_piece(p)
        return redirect("historique_pieces")
    return render(request, "historique/pieces.html", {
        "pieces": PieceImportee.objects.filter(statut="a_ranger").select_related("lot")[:50],
        "categories": Document.CATEGORIES, "dossiers": Dossier.objects.filter(archive=False)})


def fichier_piece(request, pk):
    p = get_object_or_404(PieceImportee, pk=pk, statut="a_ranger")
    if not p.fichier:
        raise Http404
    return FileResponse(p.fichier.open("rb"), content_type=p.type_mime or "application/octet-stream")
