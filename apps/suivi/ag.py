"""Préparation de l'assemblée générale : bilan de la période, tableau de bord du syndic, rapport du CS."""
from collections import Counter
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from apps.discussions.models import Dossier
from apps.residence.models import Reglages
from apps.votes.models import Decision

from .models import Action, RapportAG


def periode_par_defaut():
    r = Reglages.actuels()
    au = timezone.localdate()
    if r.date_ag and r.date_ag > au:
        au = r.date_ag
    return au - timedelta(days=365), au


def statistiques_syndic(du=None, au=None):
    from apps.syndic.models import Echange, Question

    qs = Question.objects.exclude(numero="").select_related("dossier")
    if du:
        qs = qs.filter(envoyee_le__date__gte=du)
    if au:
        qs = qs.filter(envoyee_le__date__lte=au)
    questions = list(qs)
    premieres = {}
    for e in Echange.objects.filter(type=Echange.REPONSE, question__in=questions).order_by("le"):
        premieres.setdefault(e.question_id, e.le)
    delais = [(premieres[q.pk] - q.envoyee_le).days for q in questions if q.pk in premieres and q.envoyee_le]
    maintenant = timezone.now()
    sans_reponse = sorted(
        [{"q": q, "jours": (maintenant - q.envoyee_le).days} for q in questions
         if q.statut == Question.ENVOYEE and q.envoyee_le], key=lambda x: -x["jours"])
    par_dossier = Counter(q.dossier.titre for q in questions)
    par_annee = {}
    for q in questions:
        a = par_annee.setdefault(q.envoyee_le.year, {"envoyees": 0, "repondues": 0, "delais": []})
        a["envoyees"] += 1
        if q.pk in premieres:
            a["repondues"] += 1
            a["delais"].append((premieres[q.pk] - q.envoyee_le).days)
    for a in par_annee.values():
        a["delai_moyen"] = round(sum(a["delais"]) / len(a["delais"]), 1) if a["delais"] else None
    relances = Echange.objects.filter(type=Echange.RELANCE, question__in=questions).count()
    return {
        "envoyees": len(questions), "repondues": len(premieres), "sans_reponse": sans_reponse,
        "en_retard": [x for x in sans_reponse if x["q"].en_retard()],
        "delai_moyen": round(sum(delais) / len(delais), 1) if delais else None,
        "delai_max": max(delais) if delais else None, "relances": relances,
        "par_dossier": par_dossier.most_common(), "par_annee": sorted(par_annee.items(), reverse=True),
    }


def bilan(du, au):
    from apps.contrats.models import Contrat
    from apps.contrats.services import hausse
    from apps.reunions.models import Reunion

    decisions = Decision.objects.filter(date__date__range=(du, au)).select_related("proposition__discussion__dossier")
    return {
        "du": du, "au": au,
        "decisions": decisions, "nb_adoptees": sum(1 for d in decisions if d.adoptee),
        "syndic": statistiques_syndic(du, au),
        "dossiers": Dossier.objects.filter(archive=False).filter(Q(pour_ag=True) | Q(discussions__derniere_activite__date__gte=du))
        .distinct().exclude(titre="Conseil syndical"),
        "pour_ag": Dossier.objects.filter(archive=False, pour_ag=True),
        "reunions": Reunion.objects.filter(date__date__range=(du, au)).count(),
        "actions_faites": Action.objects.filter(faite_le__date__range=(du, au)).count(),
        "contrats": [(c, hausse(c)) for c in Contrat.objects.filter(actif=True)],
    }


def texte_bilan(b):
    lignes = [f"Période du {b['du']:%d/%m/%Y} au {b['au']:%d/%m/%Y}.", f"Réunions du conseil : {b['reunions']}.",
              f"Décisions : {b['decisions'].count()} dont {b['nb_adoptees']} adoptées."]
    for d in b["decisions"]:
        lignes.append(f"- {d.numero} ({d.proposition.discussion.dossier}) : {d.intitule} — {d.resultat}. {d.texte[:300]}")
    s = b["syndic"]
    lignes.append(f"\nQuestions au syndic : {s['envoyees']} envoyées, {s['repondues']} avec réponse, "
                  f"délai moyen {s['delai_moyen'] or '—'} jours, {s['relances']} relances, "
                  f"{len(s['sans_reponse'])} toujours sans réponse.")
    for x in s["sans_reponse"][:15]:
        lignes.append(f"- {x['q'].numero} ({x['q'].dossier}) sans réponse depuis {x['jours']} jours : {x['q'].texte[:200]}")
    lignes.append("\nDossiers :")
    lignes += [f"- {d.titre} : étape « {d.nom_phase} »" + (" (à présenter à l'AG)" if d.pour_ag else "")
               for d in b["dossiers"]]
    if b["contrats"]:
        lignes.append("\nContrats :")
        lignes += [f"- {c} : {c.montant_annuel or '?'} € par an" + (f", {h:+} %" if h else "") for c, h in b["contrats"]]
    return "\n".join(lignes)


def preparer_rapport(du, au, membre):
    from apps.assistant.client import appeler

    r = Reglages.actuels()
    texte = appeler("rapport_ag", [{"type": "text", "text": (
        f"Rédige le compte rendu d'activité du conseil syndical de la résidence {r.nom_residence} pour l'assemblée "
        "générale. Plan : le rôle du conseil en deux phrases, les réunions, les décisions prises (avec leur numéro), "
        "le suivi des dossiers, les relations avec le syndic (délais de réponse, questions restées sans réponse, "
        "sans jugement), les contrats, puis les sujets à venir. Phrases courtes, mots simples, ton neutre et factuel. "
        "N'invente rien : appuie-toi seulement sur les éléments ci-dessous. Ne nomme aucun membre et ne détaille pas "
        "qui a voté quoi. Signe « Le conseil syndical ». N'ajoute pas d'avertissement.\n\n" + texte_bilan(bilan(du, au)))}],
        membre=membre)
    return RapportAG.objects.create(du=du, au=au, texte=texte, modifie_par=membre)
