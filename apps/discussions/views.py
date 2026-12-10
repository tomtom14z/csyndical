import mimetypes
from itertools import groupby

from django.contrib import messages
from django.contrib.postgres.search import SearchQuery, SearchVector
from django.db import transaction
from django.db.models import Max, Q
from django.http import FileResponse, Http404, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.votes.models import Proposition

from .forms import DiscussionForm, NouvelleDiscussionForm, verifier_pieces
from .models import Discussion, Dossier, Message, PieceJointe, Reaction
from .notifications import notifier_message


def liste(request):
    qs = Discussion.objects.select_related("dossier")
    q = request.GET.get("q", "").strip()
    dossier = request.GET.get("dossier")
    if dossier:
        qs = qs.filter(dossier_id=dossier)
    if q:
        vecteur = SearchVector("titre", "messages__texte", config="french")
        qs = qs.annotate(recherche=vecteur).filter(
            Q(recherche=SearchQuery(q, config="french")) | Q(titre__icontains=q) | Q(messages__texte__icontains=q)
        ).distinct()
    discussions = list(qs[:200])
    for d in discussions:
        d.nb_non_lus = d.non_lus_pour(request.user)
        d.dernier = d.messages.filter(retire_le__isnull=True).select_related("auteur").last()
    return render(request, "discussions/liste.html", {
        "discussions": discussions, "q": q, "dossiers": Dossier.objects.filter(archive=False),
        "dossier_actif": dossier,
    })


@transaction.atomic
def nouvelle(request):
    form = NouvelleDiscussionForm(request.POST or None, initial={"dossier": request.GET.get("dossier")})
    if request.method == "POST" and form.is_valid():
        try:
            pieces = verifier_pieces(request.FILES.getlist("pieces"))
        except Exception as e:  # ValidationError
            form.add_error(None, e)
        else:
            dossier = form.cleaned_data["dossier"] or Dossier.objects.create(
                titre=form.cleaned_data["nouveau_dossier"].strip())
            d = Discussion.objects.create(titre=form.cleaned_data["titre"], dossier=dossier, auteur=request.user)
            m = _publier(d, request.user, form.cleaned_data["texte"], pieces)
            transaction.on_commit(lambda: notifier_message(m))
            return redirect(d)
    return render(request, "discussions/nouvelle.html", {"form": form})


def _publier(discussion, auteur, texte, pieces=(), cite=None):
    m = Message.objects.create(discussion=discussion, auteur=auteur, texte=texte.strip(), cite=cite)
    for f in pieces:
        PieceJointe.objects.create(
            message=m, fichier=f, nom=f.name[:200], taille=f.size,
            type_mime=f.content_type or mimetypes.guess_type(f.name)[0] or "")
    discussion.derniere_activite = m.cree_le
    discussion.save(update_fields=["derniere_activite"])
    discussion.marquer_lu(auteur)
    return m


def _fil(discussion):
    """Messages et événements (votes, résultats) dans l'ordre, regroupés par jour."""
    elements = [("message", m.cree_le, m) for m in discussion.messages.select_related("auteur", "cite__auteur")
                .prefetch_related("pieces", "reactions", "revisions")]
    for p in discussion.propositions.select_related("auteur"):
        elements.append(("vote", p.ouverte_le, p))
        if p.cloturee_le and p.statut != Proposition.REMPLACEE:
            elements.append(("resultat", p.cloturee_le, p))
    elements.sort(key=lambda e: e[1])
    jours = []
    precedent_auteur = None
    for jour, groupe in groupby(elements, key=lambda e: timezone.localtime(e[1]).date()):
        items = []
        for genre, quand, obj in groupe:
            suite = genre == "message" and precedent_auteur == obj.auteur_id
            items.append({"genre": genre, "quand": quand, "obj": obj, "suite": suite})
            precedent_auteur = obj.auteur_id if genre == "message" else None
        jours.append({"jour": jour, "items": items})
        precedent_auteur = None
    return jours


def detail(request, pk):
    d = get_object_or_404(Discussion.objects.select_related("dossier"), pk=pk)
    form_erreur = None
    if request.method == "POST":
        texte = request.POST.get("texte", "").strip()
        try:
            pieces = verifier_pieces(request.FILES.getlist("pieces"))
        except Exception as e:
            form_erreur = e.messages[0] if hasattr(e, "messages") else str(e)
            pieces = None
        if pieces is not None and (texte or pieces):
            cite = Message.objects.filter(discussion=d, pk=request.POST.get("cite") or 0).first()
            with transaction.atomic():
                m = _publier(d, request.user, texte or "(pièce jointe)", pieces, cite)
                transaction.on_commit(lambda: notifier_message(m))
                if "@assistant" in m.texte.lower():
                    from apps.assistant.fonctions import lancer
                    transaction.on_commit(lambda: lancer("repondre", m.pk, discussion_id=d.pk))
            if request.htmx:
                return render(request, "discussions/_fil.html", {"discussion": d, "jours": _fil(d), "today": timezone.localdate()})
            return redirect(d)
    d.marquer_lu(request.user)
    ctx = {"discussion": d, "jours": _fil(d), "erreur": form_erreur, "today": timezone.localdate(),
           "cite": Message.objects.filter(discussion=d, pk=request.GET.get("citer") or 0).first()}
    return render(request, "discussions/detail.html", ctx)


def modifier_discussion(request, pk):
    d = get_object_or_404(Discussion, pk=pk)
    form = DiscussionForm(request.POST or None, instance=d)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "C'est enregistré.")
        return redirect(d)
    return render(request, "discussions/modifier.html", {"form": form, "discussion": d})


def _mon_message(request, pk):
    m = get_object_or_404(Message, pk=pk)
    if m.auteur_id != request.user.pk or m.retire:
        raise Http404
    return m


def modifier_message(request, pk):
    m = _mon_message(request, pk)
    if request.method == "POST":
        texte = request.POST.get("texte", "").strip()
        if texte and texte != m.texte:
            m.modifier(texte)
        return redirect(m.discussion)
    return render(request, "discussions/modifier_message.html", {"message": m})


def retirer_message(request, pk):
    """Confirmation en clair avant de retirer un message."""
    m = _mon_message(request, pk)
    if request.method == "POST":
        m.retirer()
        messages.success(request, "Votre message est retiré. Il reste la mention « message retiré ».")
        return redirect(m.discussion)
    return render(request, "discussions/retirer_message.html", {"message": m})


@require_POST
def reagir(request, pk, type_):
    m = get_object_or_404(Message, pk=pk)
    if type_ not in dict(Reaction.TYPES):
        raise Http404
    r, cree = Reaction.objects.get_or_create(message=m, membre=request.user, type=type_)
    if not cree:
        r.delete()
    if request.htmx:
        return render(request, "discussions/_reactions.html", {"m": m})
    return redirect(m.discussion)


def piece(request, pk):
    p = get_object_or_404(PieceJointe, pk=pk)
    if p.message.retire:
        return HttpResponseForbidden()
    reponse = FileResponse(p.fichier.open("rb"), content_type=p.type_mime or "application/octet-stream")
    inline = p.est_pdf or p.est_image
    reponse["Content-Disposition"] = f'{"inline" if inline else "attachment"}; filename="{p.nom}"'
    return reponse


def dossiers(request):
    ds = Dossier.objects.filter(archive=False).annotate(activite=Max("discussions__derniere_activite"))
    return render(request, "discussions/dossiers.html", {"dossiers": ds})
