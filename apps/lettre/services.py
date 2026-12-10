from datetime import timedelta

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Membre
from apps.discussions.models import discussion_systeme
from apps.residence.emails import programmer, programmer_externe
from apps.residence.models import Journal, Reglages
from apps.votes.models import Decision, Proposition
from apps.votes.services import RegleNonRespectee, proposition_cloturee, valider_en_72h

from .models import Coproprietaire, Lettre, VersionLettre


def matiere(depuis):
    """Ce que la lettre peut contenir : jamais les discussions internes ni qui a voté quoi."""
    from apps.syndic.models import Echange

    lignes = ["Décisions prises :"]
    for d in Decision.objects.filter(date__gte=depuis, adoptee=True).select_related("proposition__discussion__dossier"):
        lignes.append(f"- {d.numero} ({d.proposition.discussion.dossier}) : {d.intitule}. {d.texte[:400]}")
    lignes.append("\nÉchanges avec le syndic :")
    for e in Echange.objects.filter(le__gte=depuis).exclude(type=Echange.INTERNE).select_related("question__dossier"):
        lignes.append(f"- {e.question.numero} ({e.question.dossier}) {e.get_type_display()} : {e.texte[:400]}")
    try:
        from apps.suivi.models import dossiers_et_phases
        lignes.append("\nAvancement des dossiers :")
        lignes += [f"- {t}" for t in dossiers_et_phases()]
    except ImportError:
        pass
    return "\n".join(lignes)


def preparer(avant_ag=False, membre=None):
    from apps.assistant.client import appeler

    precedente = Lettre.objects.filter(statut=Lettre.ENVOYEE).first()
    depuis = precedente.envoyee_le if precedente else timezone.now() - timedelta(days=92)
    r = Reglages.actuels()
    texte = appeler("lettre_coproprietaires", [{"type": "text", "text": (
        f"Rédige la lettre d'information du conseil syndical aux copropriétaires de la résidence {r.nom_residence}"
        f"{' avant l assemblée générale' if avant_ag else ''}. Plan : rappel des épisodes précédents, avancées de "
        "chaque dossier depuis la dernière lettre, décisions prises, réponses obtenues du syndic, prochaines étapes. "
        "Ton neutre, simple, factuel. Ne mets aucun nom de membre ni le détail des votes. Signe « Le conseil "
        "syndical ». N'ajoute pas d'avertissement.\n\n"
        f"Dernière lettre :\n{precedente.texte[:3000] if precedente else '(aucune)'}\n\nMatière :\n{matiere(depuis)}")}],
        membre=membre)
    titre = f"Lettre du conseil syndical — {timezone.localdate():%B %Y}" + (" (avant l'AG)" if avant_ag else "")
    lettre = Lettre.objects.create(titre=titre, texte=texte, avant_ag=avant_ag)
    for m in Membre.objects.filter(is_active=True):
        programmer(m, "La lettre aux copropriétaires est prête à relire", "lettre_a_relire",
                   {"url": lettre.get_absolute_url(), "titre": titre})
    return lettre


def lettre_trimestrielle():
    """Tâche quotidienne : prépare une lettre tous les 3 mois."""
    derniere = Lettre.objects.first()
    if derniere and timezone.now() - derniere.cree_le < timedelta(days=91):
        return None
    from apps.assistant.client import AssistantIndisponible
    try:
        return preparer()
    except AssistantIndisponible:
        return None


def corriger(lettre, membre, texte):
    if lettre.statut not in (Lettre.BROUILLON, Lettre.VALIDATION):
        raise RegleNonRespectee("Cette lettre est déjà validée.")
    VersionLettre.objects.create(lettre=lettre, texte=lettre.texte, auteur=membre)
    lettre.texte = texte
    lettre.save(update_fields=["texte"])
    if lettre.statut == Lettre.VALIDATION and lettre.validation and lettre.validation.est_ouverte:
        # Le texte a changé : on recommence la validation.
        from apps.votes.services import amender
        lettre.validation = amender(lettre.validation, lettre.validation.auteur, lettre.validation.titre,
                                    f"Texte de la lettre :\n\n{texte}")
        lettre.save(update_fields=["validation"])


@transaction.atomic
def soumettre(lettre, membre):
    d = discussion_systeme("Lettre aux copropriétaires", auteur=membre)
    lettre.validation = valider_en_72h(d, membre, f"Valider : {lettre.titre}", f"Texte de la lettre :\n\n{lettre.texte}",
                                       objet=("lettre", lettre.pk))
    lettre.statut = Lettre.VALIDATION
    lettre.save(update_fields=["validation", "statut"])


def _apres_validation(sender, proposition, **kw):
    if proposition.objet_type != "lettre":
        return
    lettre = Lettre.objects.filter(pk=proposition.objet_id).first()
    if lettre and lettre.statut == Lettre.VALIDATION:
        lettre.statut = Lettre.VALIDEE if proposition.statut == Proposition.ADOPTEE else Lettre.BROUILLON
        lettre.save(update_fields=["statut"])


proposition_cloturee.connect(_apres_validation)


def envoyer(lettre, membre, site_url):
    if lettre.statut != Lettre.VALIDEE:
        raise RegleNonRespectee("La lettre doit d'abord être validée par les membres.")
    r = Reglages.actuels()
    destinataires = Coproprietaire.objects.filter(desinscrit_le__isnull=True)
    for c in destinataires:
        lien = site_url + reverse("desinscription", args=[c.jeton])
        programmer_externe([c.email], lettre.titre, f"{lettre.texte}\n\n—\nVous recevez cette lettre du conseil "
                           f"syndical de {r.nom_residence}. Votre adresse ne sert qu'à cela. Pour ne plus la "
                           f"recevoir : {lien}")
    lettre.statut, lettre.envoyee_le, lettre.envoyee_par = Lettre.ENVOYEE, timezone.now(), membre
    lettre.nb_destinataires = destinataires.count()
    lettre.save()
    Journal.noter(membre, "lettre_envoyee", f"{lettre.titre} ({lettre.nb_destinataires})")
