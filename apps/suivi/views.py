import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.models import Membre
from apps.discussions.models import Dossier, Message
from apps.votes.services import RegleNonRespectee

from . import ag, services
from .models import MODELES, Action, Attendu, RapportAG, Sujet


def _membres():
    return Membre.objects.filter(is_active=True, est_assistant=False)


def suivi(request):
    vue = request.GET.get("vue", "trier")
    dossiers = Dossier.objects.filter(archive=False).exclude(titre="Conseil syndical").select_related("porteur")
    colonnes = {}
    for d in dossiers:
        colonnes.setdefault(d.nom_phase or "Sans étape", []).append(d)
    ordre = []
    for etapes in MODELES.values():
        for e in etapes:
            if e["nom"] not in ordre:
                ordre.append(e["nom"])
    return render(request, "suivi/suivi.html", {
        "vue": vue,
        "sujets": Sujet.objects.filter(statut="a_trier").select_related("cree_par"),
        "dossiers": dossiers,
        "colonnes": [(nom, colonnes[nom]) for nom in ordre + ["Sans étape"] if nom in colonnes],
        "mes_actions": Action.objects.filter(porteur=request.user, faite_le__isnull=True),
        "tous_dossiers": Dossier.objects.filter(archive=False).order_by("titre"),
    })


def dossier(request, pk):
    d = get_object_or_404(Dossier, pk=pk)
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "suivante":
                services.phase_suivante(d, request.user)
                messages.success(request, f"Le dossier passe à l'étape « {d.nom_phase} ».")
            elif action == "precedente":
                services.phase_precedente(d, request.user)
            elif action == "cocher":
                a = get_object_or_404(Attendu, pk=request.POST.get("attendu"), dossier=d)
                services.cocher(a, request.user, fait=a.fait_le is None)
            elif action == "attendu":
                texte = request.POST.get("texte", "").strip()
                if texte:
                    Attendu.objects.create(dossier=d, phase=d.phase, texte=texte[:200])
            elif action == "infos":
                d.porteur = _membres().filter(pk=request.POST.get("porteur") or 0).first()
                d.echeance = request.POST.get("echeance") or None
                d.pour_ag = request.POST.get("pour_ag") == "1"
                d.save(update_fields=["porteur", "echeance", "pour_ag"])
                messages.success(request, "C'est enregistré.")
            elif action == "modele" and request.POST.get("modele") in MODELES:
                services.appliquer_modele(d, request.POST["modele"])
                messages.success(request, "Les étapes du dossier ont été remises selon le type choisi.")
            elif action == "archiver":
                d.archive = True
                d.save(update_fields=["archive"])
                messages.success(request, "Le dossier est rangé dans les archives.")
                return redirect("suivi")
        except RegleNonRespectee as e:
            messages.error(request, str(e))
        return redirect(d)
    etapes = []
    attendus = list(d.attendus.select_related("porteur", "fait_par"))
    for i, ph in enumerate(d.phases):
        etapes.append({"i": i, "nom": ph["nom"], "decision": ph.get("decision"), "fait": i < d.phase,
                       "courante": i == d.phase, "attendus": [a for a in attendus if a.phase == i]})
    return render(request, "suivi/dossier.html", {
        "d": d, "etapes": etapes, "membres": _membres(), "modeles": Dossier.MODELES,
        "decision": services.decision_du_dossier(d),
        "discussions": d.discussions.all()[:20],
        "actions": d.actions.filter(faite_le__isnull=True),
        "sujets": d.sujets.all()[:10],
        "suivante": d.phases[d.phase + 1] if d.phase + 1 < len(d.phases) else None,
        "restants": services.attendus_restants(d),
    })


def sujet(request, pk):
    s = get_object_or_404(Sujet, pk=pk)
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "ranger":
                d = get_object_or_404(Dossier, pk=request.POST.get("dossier"))
                services.ranger(s, d, request.user)
                messages.success(request, f"Rangé dans « {d} ».")
            elif action == "nouveau":
                d = services.nouveau_dossier_depuis(s, request.user, request.POST.get("modele") or "autre")
                messages.success(request, "Un nouveau dossier est créé.")
                return redirect(d)
            elif action == "classer":
                services.classer(s, request.user, request.POST.get("motif", ""))
                messages.success(request, "Classé. Le motif reste visible.")
            return redirect("suivi")
        except RegleNonRespectee as e:
            messages.error(request, str(e))
    return render(request, "suivi/sujet.html", {"s": s, "dossiers": Dossier.objects.filter(archive=False),
                                                "modeles": Dossier.MODELES})


@require_POST
def a_traiter(request, pk):
    """« À traiter » sur un message : il devient un sujet à trier."""
    m = get_object_or_404(Message, pk=pk)
    Sujet.objects.create(titre=(request.POST.get("titre") or m.texte)[:200].strip() or "Sujet", description=m.texte,
                         source="message", message=m, cree_par=request.user)
    messages.success(request, "C'est noté dans « À trier ».")
    return redirect(m.discussion)


def signaler(request):
    erreur = None
    if request.method == "POST":
        titre = request.POST.get("titre", "").strip()
        photo = request.FILES.get("photo")
        if not titre:
            erreur = "Dites en quelques mots ce que vous avez vu."
        elif photo and photo.size > settings.TAILLE_MAX_PIECE_JOINTE:
            erreur = "La photo est trop lourde."
        else:
            Sujet.objects.create(titre=titre[:200], description=request.POST.get("description", "").strip(),
                                 lieu=request.POST.get("lieu", "").strip()[:120], photo=photo or "",
                                 source="signalement", cree_par=request.user)
            messages.success(request, "Merci, c'est signalé. Les membres le verront dans « À trier ».")
            return redirect("suivi")
    return render(request, "suivi/signaler.html", {"erreur": erreur})


def actions(request):
    if request.method == "POST":
        if request.POST.get("action") == "faite":
            a = get_object_or_404(Action, pk=request.POST.get("id"))
            a.faite_le = None if a.faite_le else timezone.now()
            a.save(update_fields=["faite_le"])
        elif request.POST.get("titre", "").strip():
            Action.objects.create(titre=request.POST["titre"].strip()[:250],
                                  porteur=_membres().filter(pk=request.POST.get("porteur") or 0).first(),
                                  echeance=request.POST.get("echeance") or None,
                                  dossier=Dossier.objects.filter(pk=request.POST.get("dossier") or 0).first())
            messages.success(request, "Action ajoutée.")
        return redirect(request.POST.get("retour") or "actions")
    tout = request.GET.get("tout") == "1"
    qs = Action.objects.select_related("porteur", "dossier")
    if not tout:
        qs = qs.filter(faite_le__isnull=True)
    return render(request, "suivi/actions.html", {"actions": qs, "tout": tout, "membres": _membres(),
                                                  "dossiers": Dossier.objects.filter(archive=False),
                                                  "aujourd_hui": timezone.localdate()})


def echeancier(request):
    if request.method == "POST":
        request.user.jeton_calendrier = secrets.token_urlsafe(24)
        request.user.save(update_fields=["jeton_calendrier"])
        return redirect("echeancier")
    lien = None
    if request.user.jeton_calendrier:
        lien = request.build_absolute_uri(f"/calendrier/{request.user.jeton_calendrier}.ics")
    return render(request, "suivi/echeancier.html", {
        "items": services.echeancier(depuis=timezone.localdate() - timedelta(days=7)),
        "aujourd_hui": timezone.localdate(), "lien": lien})


@login_not_required
def calendrier(request, jeton):
    if len(jeton) < 20:
        raise Http404
    membre = Membre.objects.filter(jeton_calendrier=jeton, is_active=True).first()
    if not membre:
        raise Http404
    return HttpResponse(services.calendrier_ics(membre, settings.SITE_URL), content_type="text/calendar; charset=utf-8")


def _periode(request):
    from datetime import date
    du, au = ag.periode_par_defaut()
    try:
        du = date.fromisoformat(request.GET.get("du") or str(du))
        au = date.fromisoformat(request.GET.get("au") or str(au))
    except ValueError:
        pass
    return du, au


def dossiers_ag(request):
    """Préparer l'assemblée générale : bilan de l'année, exports, rapport du CS."""
    du, au = _periode(request)
    rapport = RapportAG.objects.first()
    if request.method == "POST":
        if request.POST.get("action") == "rapport":
            from apps.assistant.client import AssistantIndisponible
            try:
                ag.preparer_rapport(du, au, request.user)
                messages.success(request, "Le brouillon du rapport est prêt. Relisez-le et corrigez-le.")
            except AssistantIndisponible as e:
                messages.error(request, str(e))
        elif request.POST.get("action") == "corriger" and rapport:
            rapport.texte = request.POST.get("texte", "").strip()
            rapport.modifie_par = request.user
            rapport.save(update_fields=["texte", "modifie_par"])
            messages.success(request, "C'est enregistré.")
        return redirect(f"{request.path}?du={du}&au={au}")
    b = ag.bilan(du, au)
    gabarit = "suivi/ag_imprimer.html" if request.GET.get("imprimer") else "suivi/ag.html"
    return render(request, gabarit, {**b, "rapport": rapport})


def tableau_syndic(request):
    return render(request, "suivi/tableau_syndic.html", {"s": ag.statistiques_syndic(),
                                                         "imprimer": request.GET.get("imprimer")})


def photo_sujet(request, pk):
    s = get_object_or_404(Sujet, pk=pk)
    if not s.photo:
        raise Http404
    return FileResponse(s.photo.open("rb"))
