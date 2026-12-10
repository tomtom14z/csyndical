from datetime import datetime

from django.conf import settings
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.accounts.models import Membre
from apps.discussions.models import Dossier
from apps.syndic.services import peut_ecrire_au_syndic
from apps.votes.services import RegleNonRespectee

from . import services
from .models import PointODJ, Presence, Reunion, Saisie


def _membres():
    return Membre.objects.filter(is_active=True, est_assistant=False)


def reunions(request):
    erreur = None
    if request.method == "POST":
        try:
            jour = datetime.strptime(f"{request.POST.get('jour')} {request.POST.get('heure') or '18:00'}",
                                     "%Y-%m-%d %H:%M")
        except ValueError:
            erreur = "Indiquez le jour et l'heure."
        else:
            r = Reunion.objects.create(
                titre=request.POST.get("titre", "").strip() or "Réunion du conseil syndical",
                date=timezone.make_aware(jour), lieu=request.POST.get("lieu", "").strip(),
                avec_syndic=request.POST.get("avec_syndic") == "1", cree_par=request.user, animateur=request.user)
            messages.success(request, "La réunion est créée. Préparez maintenant l'ordre du jour.")
            return redirect(r)
    maintenant = timezone.now()
    return render(request, "reunions/liste.html", {
        "a_venir": Reunion.objects.exclude(statut=Reunion.CR_ENVOYE).order_by("date"),
        "passees": Reunion.objects.filter(statut=Reunion.CR_ENVOYE)[:20], "erreur": erreur,
        "maintenant": maintenant})


def reunion(request, pk):
    r = get_object_or_404(Reunion, pk=pk)
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "point":
                services.ajouter_point(
                    r, request.POST.get("titre", ""), request.user,
                    duree_min=int(request.POST.get("duree") or 10),
                    objectif=request.POST.get("objectif") or "discussion",
                    pour_syndic=request.POST.get("pour_syndic") == "1",
                    question_id=request.POST.get("question") or None,
                    dossier_id=request.POST.get("dossier") or None)
            elif action in ("haut", "bas"):
                services.deplacer(get_object_or_404(PointODJ, pk=request.POST.get("point"), reunion=r), action)
            elif action == "retirer":
                services.retirer_point(get_object_or_404(PointODJ, pk=request.POST.get("point"), reunion=r))
            elif action == "soumettre":
                services.soumettre_odj(r, request.user)
                messages.success(request, "Les membres ont 72 h pour valider l'ordre du jour.")
            elif action == "envoyer_odj":
                services.envoyer_odj(r, request.user)
                messages.success(request, "L'ordre du jour est parti au syndic.")
            elif action == "roles":
                for champ in ("animateur", "gardien_temps", "secretaire"):
                    setattr(r, champ, _membres().filter(pk=request.POST.get(champ) or 0).first())
                r.save(update_fields=["animateur", "gardien_temps", "secretaire"])
                messages.success(request, "C'est enregistré.")
            elif action == "demarrer":
                services.demarrer(r, request.user)
                return redirect("seance", pk=r.pk)
        except (RegleNonRespectee, ValueError) as e:
            messages.error(request, str(e))
        return redirect(r)
    return render(request, "reunions/reunion.html", {
        "r": r, "points": r.points.select_related("porteur"), "membres": _membres(),
        "suggestions": services.suggestions(r) if r.odj_modifiable else [],
        "peut_ecrire": peut_ecrire_au_syndic(request.user),
        "dossiers": Dossier.objects.filter(archive=False)})


def seance(request, pk):
    """Mode réunion : le point en cours, le minuteur, la prise de notes."""
    r = get_object_or_404(Reunion, pk=pk)
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "suivant":
                services.point_suivant(r)
            elif action == "prolonger":
                services.prolonger(r)
            elif action == "reporter":
                services.reporter(r, request.user)
            elif action == "en_ligne":
                services.poursuivre_en_ligne(r, request.user)
            elif action == "noter":
                services.saisir(r, request.user, request.POST.get("type") or Saisie.NOTE, request.POST.get("texte", ""),
                                porteur=_membres().filter(pk=request.POST.get("porteur") or 0).first(),
                                echeance=request.POST.get("echeance") or None)
            elif action == "presences":
                presents = set(request.POST.getlist("presents"))
                accords = set(request.POST.getlist("accords"))
                for p in r.presences.all():
                    p.present = str(p.membre_id) in presents
                    p.accord_enregistrement = str(p.membre_id) in accords
                    p.save(update_fields=["present", "accord_enregistrement"])
                r.accord_enregistrement = request.POST.get("accord_syndic") == "1"
                r.save(update_fields=["accord_enregistrement"])
            elif action == "audio":
                f = request.FILES.get("audio")
                if not services.enregistrement_autorise(r):
                    raise RegleNonRespectee("Tous les présents doivent d'abord accepter l'enregistrement.")
                if f:
                    r.audio = f
                    r.save(update_fields=["audio"])
                    messages.success(request, "L'enregistrement est déposé. Il sera effacé après la validation du "
                                              "compte rendu.")
            elif action == "terminer":
                services.terminer(r, request.user)
                messages.success(request, "Réunion terminée. Les actions et les sujets notés sont rangés.")
                return redirect("compte_rendu", pk=r.pk)
        except RegleNonRespectee as e:
            messages.error(request, str(e))
        return redirect("seance", pk=r.pk)
    if r.statut != Reunion.EN_COURS:
        return redirect(r)
    point = services.point_en_cours(r)
    return render(request, "reunions/seance.html", {
        "r": r, "point": point, "points": r.points.all(), "membres": _membres(),
        "presences": r.presences.select_related("membre"),
        "saisies": r.saisies.select_related("porteur").order_by("-cree_le")[:30],
        "types": Saisie.TYPES, "autorise": services.enregistrement_autorise(r),
        "quorum": services.quorum_atteint(r),
        "nb_presents": r.presences.filter(present=True).count(),
        "reste_apres": sum(p.duree_min for p in r.points.filter(statut="a_venir")),
        "debut_point": int(point.debut.timestamp() * 1000) if point and point.debut else 0,
        "duree_point": point.duree_totale_min * 60 if point else 0})


def compte_rendu(request, pk):
    r = get_object_or_404(Reunion, pk=pk)
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "transcrire":
                services.transcrire(r)
                messages.success(request, "La transcription est prête.")
            elif action == "rediger":
                services.rediger_cr(r, request.user)
                messages.success(request, "Un premier texte est prêt. Relisez-le et corrigez-le.")
            elif action == "texte":
                r.cr_texte = request.POST.get("texte", "").strip()
                r.notes = request.POST.get("notes", r.notes)
                r.save(update_fields=["cr_texte", "notes"])
                if r.statut == Reunion.CR_VALIDATION:
                    services.soumettre_cr(r, request.user)
                messages.success(request, "C'est enregistré.")
            elif action == "soumettre":
                services.soumettre_cr(r, request.user)
                messages.success(request, "Les membres ont 72 h pour valider le compte rendu.")
            elif action == "envoyer":
                services.envoyer_cr(r, request.user)
                messages.success(request, "Le compte rendu est parti au syndic.")
        except RegleNonRespectee as e:
            messages.error(request, str(e))
        return redirect("compte_rendu", pk=r.pk)
    return render(request, "reunions/compte_rendu.html", {
        "r": r, "peut_ecrire": peut_ecrire_au_syndic(request.user),
        "transcription_possible": bool(getattr(settings, "TRANSCRIPTION_SERVICE", "")),
        "bilan": services.bilan_temps(r),
        "saisies": r.saisies.select_related("porteur", "point")})
