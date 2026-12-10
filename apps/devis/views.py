import mimetypes

from django.contrib import messages
from django.contrib.postgres.search import SearchQuery, SearchVector
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.assistant.client import etat_budget
from apps.assistant.fonctions import lancer
from apps.assistant.models import RequeteIA
from apps.discussions.models import Discussion, Dossier, Message
from apps.residence.models import Journal, Reglages

from .models import Devis, Document, Prestataire, extraire_texte

TYPES_ACCEPTES = ("application/pdf", "image/jpeg", "image/png", "image/webp", "image/heic")

CHAMPS_FICHE = ["objet", "date_document", "validite", "montant_ht", "tva", "taux_tva", "montant_ttc", "acompte",
                "delai", "garanties", "conditions_paiement"]


def liste(request):
    qs = Devis.objects.select_related("dossier", "prestataire")
    dossier = request.GET.get("dossier")
    if dossier:
        qs = qs.filter(dossier_id=dossier)
    return render(request, "devis/liste.html", {"devis": qs, "dossiers": Dossier.objects.filter(devis__isnull=False)
                                                .distinct(), "dossier": dossier})


def ajouter(request):
    discussion = Discussion.objects.filter(pk=request.GET.get("discussion") or request.POST.get("discussion") or 0).first()
    erreur = None
    if request.method == "POST":
        f = request.FILES.get("fichier")
        type_mime = (f.content_type if f else "") or mimetypes.guess_type(getattr(f, "name", ""))[0] or ""
        dossier = Dossier.objects.filter(pk=request.POST.get("dossier") or 0).first() or (
            discussion.dossier if discussion else None)
        if not f:
            erreur = "Choisissez le fichier du devis (PDF ou photo)."
        elif type_mime not in TYPES_ACCEPTES:
            erreur = "Le fichier doit être un PDF ou une photo."
        elif not dossier:
            erreur = "Choisissez un dossier."
        else:
            type_ = request.POST.get("type", Devis.DEVIS)
            if not discussion:
                discussion = Discussion.objects.create(titre=f"Devis : {dossier}", dossier=dossier, auteur=request.user)
            d = Devis.objects.create(type=type_, dossier=dossier, discussion=discussion, fichier=f,
                                     type_mime=type_mime, ajoute_par=request.user,
                                     devis_accepte=Devis.objects.filter(pk=request.POST.get("devis_accepte") or 0,
                                                                        statut="retenu").first())
            Message.objects.create(discussion=discussion, auteur=request.user,
                                   texte=f"J'ai ajouté {'une facture' if type_ == 'facture' else 'un devis'} : "
                                         f"{request.build_absolute_uri(d.get_absolute_url())}")
            discussion.derniere_activite = timezone.now()
            discussion.save(update_fields=["derniere_activite"])
            lancer("analyser_devis", d.pk, membre_id=request.user.pk, discussion_id=discussion.pk)
            messages.success(request, "C'est ajouté. L'assistant prépare la fiche : elle apparaîtra dans quelques minutes.")
            return redirect(d)
    return render(request, "devis/ajouter.html", {
        "discussion": discussion, "dossiers": Dossier.objects.filter(archive=False), "erreur": erreur,
        "retenus": Devis.objects.filter(statut="retenu", type=Devis.DEVIS).select_related("prestataire"),
        "type": request.GET.get("type", "devis")})


def fiche(request, pk):
    d = get_object_or_404(Devis.objects.select_related("dossier", "prestataire", "verifie_par"), pk=pk)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "verifier":
            d.verifie_par, d.verifie_le = request.user, timezone.now()
            d.save(update_fields=["verifie_par", "verifie_le"])
            Journal.noter(request.user, "devis_verifie", str(d.pk))
            messages.success(request, "Merci : la fiche est marquée « vérifiée ».")
        elif action == "statut" and request.POST.get("statut") in dict(Devis.STATUTS):
            d.statut = request.POST["statut"]
            d.save(update_fields=["statut"])
        elif action == "analyser":
            lancer("analyser_devis", d.pk, membre_id=request.user.pk, discussion_id=d.discussion_id)
            messages.success(request, "L'assistant relit le document.")
        else:
            for champ in CHAMPS_FICHE:
                if champ in request.POST:
                    v = request.POST[champ].strip().replace(",", ".") if champ.startswith(("montant", "tva")) else request.POST[champ].strip()
                    setattr(d, champ, v or None if champ in ("date_document", "montant_ht", "tva", "montant_ttc") else v)
            nom = request.POST.get("prestataire", "").strip()
            if nom:
                d.prestataire, _ = Prestataire.objects.get_or_create(nom=nom)
            d.verifie_par, d.verifie_le = request.user, timezone.now()
            d.save()
            messages.success(request, "Fiche enregistrée et marquée « vérifiée ».")
        return redirect(d)
    return render(request, "devis/fiche.html", {"d": d, "modifier": request.GET.get("modifier") == "1",
                                                "statuts": Devis.STATUTS})


def fichier(request, pk, modele="devis"):
    obj = get_object_or_404(Devis if modele == "devis" else Document, pk=pk)
    if not obj.fichier:
        raise Http404
    r = FileResponse(obj.fichier.open("rb"), content_type=obj.type_mime or "application/octet-stream")
    r["Content-Disposition"] = f'inline; filename="{obj.fichier.name.rsplit("/", 1)[-1]}"'
    return r


def comparer(request, dossier_pk):
    dossier = get_object_or_404(Dossier, pk=dossier_pk)
    devis = list(dossier.devis.filter(type=Devis.DEVIS).exclude(statut="ecarte").select_related("prestataire"))
    if request.method == "POST":
        discussion = devis[0].discussion if devis and devis[0].discussion else Discussion.objects.create(
            titre=f"Devis : {dossier}", dossier=dossier, auteur=request.user)
        lancer("comparer_devis", dossier.pk, membre_id=request.user.pk, discussion_id=discussion.pk)
        messages.success(request, "L'assistant prépare le comparatif. Il sera publié dans la discussion.")
        return redirect(discussion)
    lignes = [("Montant TTC", [f"{d.montant_ttc} €" if d.montant_ttc else "?" for d in devis]),
              ("Montant HT", [f"{d.montant_ht} €" if d.montant_ht else "?" for d in devis]),
              ("Acompte", [d.acompte or "?" for d in devis]),
              ("Délai", [d.delai or "?" for d in devis]),
              ("Garanties", [d.garanties or "?" for d in devis]),
              ("Validité", [d.validite or "?" for d in devis]),
              ("Fiche vérifiée", ["oui" if d.verifie_par else "non" for d in devis])]
    moins_cher = min((d for d in devis if d.montant_ttc), key=lambda d: d.montant_ttc, default=None)
    return render(request, "devis/comparer.html", {"dossier": dossier, "devis": devis, "lignes": lignes,
                                                   "moins_cher": moins_cher})


def soumettre_au_vote(request, dossier_pk):
    """Ouvre une proposition « choisir entre plusieurs possibilités » déjà remplie avec les devis."""
    dossier = get_object_or_404(Dossier, pk=dossier_pk)
    devis = dossier.devis.filter(type=Devis.DEVIS).exclude(statut="ecarte").select_related("prestataire")
    discussion = next((d.discussion for d in devis if d.discussion), None) or Discussion.objects.create(
        titre=f"Devis : {dossier}", dossier=dossier, auteur=request.user)
    from urllib.parse import urlencode
    options = [f"{d.prestataire or 'Devis'}" + (f" ({d.montant_ttc} € TTC)" if d.montant_ttc else "") for d in devis]
    query = urlencode([("procedure", "options"), ("titre", f"Choisir le devis : {dossier}")] +
                      [("options", o) for o in options])
    url = reverse("proposer", args=[discussion.pk]) + "?" + query
    return redirect(url)


# --- Prestataires ---------------------------------------------------------------

def prestataires(request):
    return render(request, "devis/prestataires.html", {"prestataires": Prestataire.objects.all()})


def prestataire(request, pk):
    p = get_object_or_404(Prestataire, pk=pk)
    if request.method == "POST":
        for champ in ("nom", "siret", "metier", "telephone", "email", "adresse", "notes"):
            if champ in request.POST:
                setattr(p, champ, request.POST[champ].strip())
        p.save()
        messages.success(request, "C'est enregistré.")
        return redirect(p)
    return render(request, "devis/prestataire.html", {"p": p, "devis": p.devis.select_related("dossier")})


# --- Bibliothèque ---------------------------------------------------------------

def documents(request):
    qs = Document.objects.filter(nouvelle_version__isnull=True)
    q = request.GET.get("q", "").strip()
    cat = request.GET.get("categorie")
    if cat:
        qs = qs.filter(categorie=cat)
    if q:
        qs = qs.annotate(rech=SearchVector("titre", "texte", config="french")).filter(
            Q(rech=SearchQuery(q, config="french")) | Q(titre__icontains=q))
    return render(request, "devis/documents.html", {"documents": qs, "q": q, "categories": Document.CATEGORIES,
                                                    "categorie": cat})


def ajouter_document(request):
    remplace = Document.objects.filter(pk=request.GET.get("remplace") or request.POST.get("remplace") or 0).first()
    erreur = None
    if request.method == "POST":
        f = request.FILES.get("fichier")
        titre = request.POST.get("titre", "").strip() or (remplace.titre if remplace else "")
        if not f or not titre:
            erreur = "Donnez un titre et choisissez le fichier."
        else:
            doc = Document(titre=titre, categorie=request.POST.get("categorie") or (remplace.categorie if remplace else "autre"),
                           fichier=f, type_mime=f.content_type or "", ajoute_par=request.user, remplace=remplace,
                           date_document=request.POST.get("date_document") or None,
                           valide_jusqua=request.POST.get("valide_jusqua") or None)
            doc.save()
            if doc.est_pdf:
                doc.texte = extraire_texte(doc.fichier)
                doc.save(update_fields=["texte"])
            messages.success(request, "Le document est dans la bibliothèque.")
            return redirect("documents")
    return render(request, "devis/ajouter_document.html", {"categories": Document.CATEGORIES, "remplace": remplace,
                                                           "erreur": erreur})


# --- Journal de l'assistant -------------------------------------------------------

def journal_ia(request):
    from django.conf import settings as reglages_site

    from apps.assistant import local
    from apps.assistant.client import TACHES, fournisseur
    taches = [{"code": code, "libelle": libelle, "prix": prix, "mode": fournisseur(code)}
              for code, (libelle, prix) in TACHES.items()]
    return render(request, "devis/journal_ia.html", {
        "requetes": RequeteIA.objects.select_related("membre")[:200], "budget": etat_budget(), "taches": taches,
        "local": local.configure(), "modele_local": reglages_site.ASSISTANT_LOCAL_MODELE,
        "cle_payante": bool(reglages_site.ANTHROPIC_API_KEY)})


def tache_assistant(request, code):
    """Passer une tâche au modèle payant, ou revenir au modèle local : toujours après confirmation."""
    from django.db.models import Avg

    from apps.assistant.client import TACHES, fournisseur
    if code not in TACHES or not request.user.est_admin_technique:
        raise Http404
    r = Reglages.actuels()
    payant = fournisseur(code) == "payant"
    if request.method == "POST":
        taches = set(r.taches_payantes or [])
        if payant:
            taches.discard(code)
        else:
            taches.add(code)
        r.taches_payantes = sorted(taches)
        r.save(update_fields=["taches_payantes"])
        Journal.noter(request.user, "tache_ia_payante" if not payant else "tache_ia_locale", TACHES[code][0])
        messages.success(request, "C'est enregistré.")
        return redirect("journal_ia")
    passes = RequeteIA.objects.filter(fonction=code).exclude(modele__startswith="local")
    return render(request, "devis/tache_assistant.html", {
        "code": code, "libelle": TACHES[code][0], "prix": TACHES[code][1], "payant": payant,
        "moyenne": passes.aggregate(m=Avg("cout_eur"))["m"], "nb_locales": RequeteIA.objects.filter(
            fonction=code, modele__startswith="local").count(), "budget": etat_budget()})


@require_POST
def basculer_assistant(request):
    if not request.user.est_admin_technique:
        raise Http404
    r = Reglages.actuels()
    r.assistant_actif = not r.assistant_actif
    r.save(update_fields=["assistant_actif"])
    Journal.noter(request.user, "assistant_active" if r.assistant_actif else "assistant_desactive")
    return redirect("journal_ia")


@require_POST
def demander(request, discussion_pk, fonction):
    d = get_object_or_404(Discussion, pk=discussion_pk)
    if fonction not in ("resumer", "reperer_questions"):
        raise Http404
    lancer(fonction, discussion_id=d.pk, membre_id=request.user.pk)
    messages.success(request, "L'assistant travaille. Sa réponse apparaîtra dans la discussion.")
    return redirect(d)
