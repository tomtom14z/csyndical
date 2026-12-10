import csv
from datetime import datetime, time, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.discussions.models import Discussion

from . import services
from .models import Decision, JetonVote, Proposition, Vote
from .services import RegleNonRespectee


def _contexte_vote(prop, membre):
    mon_vote = prop.votes.filter(membre=membre).first()
    nb_membres = services.membres_actifs().count()
    ctx = {
        "p": prop, "mon_vote": mon_vote, "nb_reponses": prop.votes.count(), "nb_membres": nb_membres,
        "quorum": services.quorum(nb_membres), "choix": prop.choix_possibles(),
        "voir_resultats": not prop.est_ouverte or not prop.resultats_masques,
    }
    if ctx["voir_resultats"]:
        ctx["depouillement"] = services.depouiller(prop)
        if not prop.secret:
            ctx["votes"] = prop.votes.select_related("membre")
    return ctx


def proposer(request, discussion_pk):
    d = get_object_or_404(Discussion, pk=discussion_pk)
    erreur = None
    data = request.POST if request.method == "POST" else request.GET
    if request.method == "POST":
        try:
            jour = datetime.strptime(data.get("echeance", ""), "%Y-%m-%d").date()
            echeance = timezone.make_aware(datetime.combine(jour, time(20, 0)))
        except ValueError:
            echeance = None
        try:
            if not data.get("titre", "").strip() or not data.get("texte", "").strip():
                raise RegleNonRespectee("Donnez un titre et expliquez votre proposition.")
            prop = services.ouvrir(
                d, request.user, data["titre"].strip(), data["texte"].strip(),
                data.get("procedure", Proposition.CONSENTEMENT), echeance=echeance,
                options=data.getlist("options"), secret=data.get("secret") == "oui",
                justification_secret=data.get("justification_secret", ""),
            )
            messages.success(request, "Votre proposition est publiée. Tous les membres sont prévenus.")
            return redirect(prop)
        except RegleNonRespectee as e:
            erreur = str(e)
    defaut = (timezone.localdate() + timedelta(days=services.Reglages.actuels().delai_vote_jours))
    return render(request, "votes/proposer.html", {
        "discussion": d, "erreur": erreur, "data": data, "procedures": Proposition.PROCEDURES,
        "echeance_defaut": defaut.isoformat(), "echeance_min": (timezone.localdate() + timedelta(days=2)).isoformat(),
        "options_vides": range(max(0, 4 - len(data.getlist("options")))),
        "options_remplies": data.getlist("options"),
    })


def proposition(request, pk):
    prop = get_object_or_404(Proposition.objects.select_related("discussion__dossier", "auteur"), pk=pk)
    erreur = None
    if request.method == "POST":
        try:
            services.voter(prop, request.user, request.POST.get("choix", ""), request.POST.get("motif", ""),
                           request.POST.get("second_choix") or None)
            if not request.htmx:
                messages.success(request, "Votre réponse est enregistrée.")
                return redirect(prop)
        except RegleNonRespectee as e:
            erreur = str(e)
    ctx = _contexte_vote(prop, request.user)
    ctx["erreur"] = erreur
    ctx["modifier"] = request.GET.get("modifier") == "1" or erreur is not None
    ctx["data"] = request.POST
    ctx["motif_initial"] = request.POST.get("motif") or (ctx["mon_vote"].motif if ctx["mon_vote"] else "")
    if request.htmx:
        return render(request, "votes/_bloc_vote.html", ctx)
    return render(request, "votes/proposition.html", ctx)


def amender(request, pk):
    prop = get_object_or_404(Proposition, pk=pk)
    if prop.auteur_id != request.user.pk:
        raise Http404
    erreur = None
    if request.method == "POST":
        try:
            nouvelle = services.amender(prop, request.user, request.POST.get("titre", prop.titre).strip(),
                                        request.POST.get("texte", "").strip())
            messages.success(request, "La proposition est modifiée." if nouvelle.pk == prop.pk else
                             "Une nouvelle version est publiée : les réponses repartent à zéro.")
            return redirect(nouvelle)
        except RegleNonRespectee as e:
            erreur = str(e)
    return render(request, "votes/amender.html", {"p": prop, "erreur": erreur, "a_des_votes": prop.votes.exists()})


def urgence(request, pk):
    prop = get_object_or_404(Proposition, pk=pk)
    erreur = None
    if request.method == "POST":
        try:
            services.declarer_urgence(prop, request.user, request.POST.get("justification", ""))
            messages.success(request, "C'est noté." if not prop.urgence else "L'urgence est déclarée : le vote se termine plus tôt.")
            return redirect(prop)
        except RegleNonRespectee as e:
            erreur = str(e)
    return render(request, "votes/urgence.html", {"p": prop, "erreur": erreur,
                                                  "deja": prop.demandeurs_urgence.filter(pk=request.user.pk).exists()})


def a_voter(request):
    ouvertes = Proposition.objects.filter(statut=Proposition.OUVERTE).select_related("discussion__dossier")
    return render(request, "votes/a_voter.html", {
        "propositions": ouvertes,
        "mes_votes": set(Vote.objects.filter(membre=request.user, proposition__in=ouvertes)
                         .values_list("proposition_id", flat=True)),
    })


# --- Vote par email (sans mot de passe, lien à usage unique) ----------------

@login_not_required
def vote_email(request, jeton):
    jv = JetonVote.trouver(jeton)
    if jv is None:
        raise Http404
    prop = jv.proposition
    choix = request.POST.get("choix") or request.GET.get("choix", "")
    etat, erreur = "confirmer", None
    if jv.utilise_le or not prop.est_ouverte:
        etat = "utilise" if prop.est_ouverte else "termine"
    elif request.method == "POST":
        try:
            services.voter(prop, jv.membre, choix, request.POST.get("motif", ""), par_email=True)
            jv.utilise_le = timezone.now()
            jv.save(update_fields=["utilise_le"])
            etat = "fait"
        except RegleNonRespectee as e:
            erreur = str(e)
    return render(request, "votes/vote_email.html", {
        "p": prop, "membre": jv.membre, "choix": choix, "libelle": dict(prop.choix_possibles()).get(choix),
        "choix_possibles": prop.choix_possibles(), "etat": etat, "erreur": erreur,
    })


# --- Registre ---------------------------------------------------------------

def registre(request):
    qs = Decision.objects.select_related("proposition__discussion__dossier")
    annee = request.GET.get("annee")
    dossier = request.GET.get("dossier")
    if annee:
        qs = qs.filter(annee=annee)
    if dossier:
        qs = qs.filter(proposition__discussion__dossier_id=dossier)
    if request.GET.get("du"):
        qs = qs.filter(date__date__gte=request.GET["du"])
    if request.GET.get("au"):
        qs = qs.filter(date__date__lte=request.GET["au"])
    if request.GET.get("export") == "csv":
        return _export_csv(qs)
    from apps.discussions.models import Dossier
    return render(request, "votes/registre.html", {
        "decisions": qs, "annees": Decision.objects.values_list("annee", flat=True).distinct(),
        "dossiers": Dossier.objects.all(), "annee": annee, "dossier": dossier,
        "historiques": _historiques(annee, dossier),
    })


def _historiques(annee, dossier):
    from apps.historique.models import DecisionHistorique
    qs = DecisionHistorique.objects.select_related("dossier")
    if annee:
        qs = qs.filter(annee=annee)
    if dossier:
        qs = qs.filter(dossier_id=dossier)
    return qs


def _export_csv(qs):
    reponse = HttpResponse(content_type="text/csv; charset=utf-8")
    reponse["Content-Disposition"] = 'attachment; filename="decisions.csv"'
    reponse.write("﻿")  # pour qu'Excel lise bien les accents
    w = csv.writer(reponse, delimiter=";")
    w.writerow(["Numéro", "Date", "Dossier", "Intitulé", "Résultat", "Procédure", "Décompte", "Texte"])
    for d in qs:
        w.writerow([d.numero, timezone.localtime(d.date).strftime("%d/%m/%Y"), d.proposition.discussion.dossier,
                    d.intitule, d.resultat, d.procedure,
                    ", ".join(f"{k} : {v}" for k, v in d.decompte.items()), d.texte])
    return reponse


def decision(request, numero):
    d = get_object_or_404(Decision.objects.select_related("proposition__discussion__dossier"), numero=numero)
    return render(request, "votes/decision.html", {"d": d})
