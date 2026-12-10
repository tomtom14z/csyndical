"""Circuit des questions au syndic. Seul le texte validé part, jamais les discussions."""
from django.core.mail import make_msgid
from django.db import transaction
from django.db.models import Avg, F
from django.utils import timezone

from apps.accounts.models import Membre
from apps.discussions.models import discussion_systeme
from apps.residence.emails import programmer, programmer_externe
from apps.residence.models import Journal, Reglages
from apps.votes.models import Proposition
from apps.votes.services import RegleNonRespectee, proposition_cloturee, valider_en_72h

from .models import Bordereau, Echange, Question


def peut_ecrire_au_syndic(membre):
    """Le porte-parole, ou le président à défaut."""
    return membre.is_active and (membre.est_porte_parole or membre.est_president)


def numero_suivant(prefixe, modele, annee=None):
    annee = annee or timezone.localdate().year
    debut = f"{prefixe}-{annee}-"
    nums = [int(n.rsplit("-", 1)[1]) for n in modele.objects.filter(numero__startswith=debut)
            .values_list("numero", flat=True) if n.rsplit("-", 1)[1].isdigit()]
    return f"{debut}{(max(nums) + 1) if nums else 1:03d}"


def brouillon_depuis_assistant(discussion, texte, contexte="", message_id=0):
    return Question.objects.create(texte=texte, contexte=contexte, dossier=discussion.dossier, discussion=discussion,
                                   message_source=discussion.messages.filter(pk=message_id).first(),
                                   auteur=Membre.assistant(), propose_par_assistant=True)


@transaction.atomic
def soumettre_a_validation(questions, membre):
    questions = [q for q in questions if q.statut == Question.BROUILLON]
    if not questions:
        raise RegleNonRespectee("Choisissez au moins une question à relire.")
    d = discussion_systeme("Questions au syndic : validations", auteur=membre)
    texte = "Questions à envoyer au syndic :\n" + "\n".join(f"- {q.texte}" for q in questions)
    prop = valider_en_72h(d, membre, f"Valider {len(questions)} question{'s' if len(questions) > 1 else ''} "
                                     "pour le syndic", texte, objet=("questions", None))
    Question.objects.filter(pk__in=[q.pk for q in questions]).update(statut=Question.VALIDATION, validation=prop)
    return prop


def valider_par_decision(questions, decision, membre):
    if not decision.adoptee:
        raise RegleNonRespectee("Cette décision n'a pas été adoptée.")
    for q in questions:
        if q.statut in (Question.BROUILLON, Question.VALIDATION):
            q.statut, q.validee_par = Question.VALIDEE, decision.numero
            q.save(update_fields=["statut", "validee_par"])
    Journal.noter(membre, "questions_validees_par_decision", decision.numero)


def _apres_validation(sender, proposition, **kw):
    if proposition.objet_type != "questions":
        return
    qs = Question.objects.filter(validation=proposition)
    if proposition.statut == Proposition.ADOPTEE:
        numero = getattr(getattr(proposition, "decision", None), "numero", "")
        qs.update(statut=Question.VALIDEE, validee_par=numero)
    elif proposition.statut != Proposition.OUVERTE:
        qs.filter(statut=Question.VALIDATION).update(statut=Question.BROUILLON)


proposition_cloturee.connect(_apres_validation)


def texte_bordereau(numero, questions):
    r = Reglages.actuels()
    blocs = []
    for q in questions:
        bloc = f"{q.numero or '[numéro attribué à l’envoi]'} — {q.texte}"
        if q.contexte:
            bloc += f"\nContexte : {q.contexte}"
        if q.reponse_souhaitee_avant:
            bloc += f"\nRéponse souhaitée avant le {q.reponse_souhaitee_avant:%d/%m/%Y}."
        blocs.append(bloc)
    return (f"Madame, Monsieur,\n\nLe conseil syndical de la résidence {r.nom_residence} vous adresse les questions "
            f"suivantes (envoi {numero}).\n\n" + "\n\n".join(blocs) +
            "\n\nMerci de rappeler le numéro de chaque question (par exemple " +
            (questions[0].numero or "Q-…") + ") dans votre réponse, en répondant simplement à ce message.\n\n"
            f"Cordialement,\nLe conseil syndical\n{r.nom_affiche}")


@transaction.atomic
def envoyer_bordereau(questions, membre):
    if not peut_ecrire_au_syndic(membre):
        raise RegleNonRespectee("Seul le porte-parole, ou le président à défaut, envoie les questions au syndic.")
    r = Reglages.actuels()
    if not r.email_syndic:
        raise RegleNonRespectee("L'adresse du syndic n'est pas renseignée (Administration > Réglages).")
    questions = [q for q in questions if q.statut == Question.VALIDEE]
    if not questions:
        raise RegleNonRespectee("Aucune question prête à partir.")
    maintenant = timezone.now()
    for q in questions:
        q.numero = numero_suivant("Q", Question)
        q.statut, q.envoyee_le = Question.ENVOYEE, maintenant
        q.save(update_fields=["numero", "statut", "envoyee_le"])
    numero = numero_suivant("B", Bordereau)
    texte = texte_bordereau(numero, questions)
    domaine = (r.email_public or "cs.invalid").split("@")[-1]
    msgid = make_msgid(domain=domaine)
    b = Bordereau.objects.create(numero=numero, texte=texte, envoye_par=membre, message_id=msgid)
    b.questions.set(questions)
    for q in questions:
        Echange.objects.create(question=q, type=Echange.QUESTION, texte=q.texte + (f"\n\n{q.contexte}" if q.contexte else ""),
                               auteur=membre, le=maintenant, message_id=msgid)
    nums = ", ".join(q.numero for q in questions)
    sujet = f"[{r.nom_affiche}] Questions du conseil syndical {numero} ({nums})"
    transaction.on_commit(lambda: programmer_externe([r.email_syndic], sujet, texte, message_id=msgid))
    Journal.noter(membre, "bordereau_envoye", f"{numero} : {nums}")
    return b


@transaction.atomic
def ecrire_au_syndic(question, membre, texte, type_):
    """Relance ou réponse du CS : seul le porte-parole (ou le président) parle au syndic."""
    if not peut_ecrire_au_syndic(membre):
        raise RegleNonRespectee("Seul le porte-parole, ou le président à défaut, écrit au syndic.")
    if question.statut not in (Question.ENVOYEE, Question.REPONDUE):
        raise RegleNonRespectee("Cette question n'a pas encore été envoyée.")
    r = Reglages.actuels()
    precedent = question.echanges.exclude(message_id="").last()
    msgid = make_msgid(domain=(r.email_public or "cs.invalid").split("@")[-1])
    e = Echange.objects.create(question=question, type=type_, texte=texte.strip(), auteur=membre, message_id=msgid)
    question.statut = Question.ENVOYEE
    question.save(update_fields=["statut"])
    mot = "Relance" if type_ == Echange.RELANCE else "Réponse du conseil syndical"
    sujet = f"[{question.numero}] {mot} : {question.texte[:60]}"
    corps = f"{texte.strip()}\n\nRappel de la question {question.numero} : {question.texte}\n\nLe conseil syndical"
    transaction.on_commit(lambda: programmer_externe(
        [r.email_syndic], sujet, corps, message_id=msgid, en_reponse_a=precedent.message_id if precedent else None))
    Journal.noter(membre, f"syndic_{type_}", question.numero)
    return e


def commenter(question, membre, texte):
    return Echange.objects.create(question=question, type=Echange.INTERNE, texte=texte.strip(), auteur=membre)


def enregistrer_reponse_syndic(questions, texte, expediteur, pieces=(), message_id=""):
    for q in questions:
        Echange.objects.create(question=q, type=Echange.REPONSE, texte=texte, expediteur_externe=expediteur,
                               pieces=list(pieces), message_id=message_id)
        q.statut = Question.REPONDUE
        q.save(update_fields=["statut"])
    nums = ", ".join(q.numero for q in questions)
    for m in Membre.objects.filter(is_active=True):
        programmer(m, f"Le syndic a répondu ({nums})", "reponse_syndic",
                   {"questions": [{"numero": q.numero, "texte": q.texte, "url": q.get_absolute_url()} for q in questions],
                    "texte": texte[:3000]})


def proposer_relances():
    """Tâche quotidienne : propose au porte-parole les relances après 15 jours sans réponse."""
    r = Reglages.actuels()
    a_relancer = [q for q in Question.objects.filter(statut=Question.ENVOYEE) if q.en_retard() and (
        not q.derniere_relance_proposee or (timezone.now() - q.derniere_relance_proposee).days >= r.delai_relance_syndic_jours)]
    if not a_relancer:
        return
    for q in a_relancer:
        q.derniere_relance_proposee = timezone.now()
        q.save(update_fields=["derniere_relance_proposee"])
    destinataires = Membre.objects.filter(is_active=True, est_porte_parole=True) or \
        Membre.objects.filter(is_active=True, est_president=True)
    for m in destinataires:
        programmer(m, f"{len(a_relancer)} question(s) au syndic sans réponse", "relances_a_faire",
                   {"questions": [{"numero": q.numero, "texte": q.texte, "url": q.get_absolute_url()} for q in a_relancer]})


def rappel_envoi_hebdomadaire():
    """Tâche du lundi : rappelle au porte-parole les questions prêtes à partir."""
    pretes = Question.objects.filter(statut=Question.VALIDEE).count()
    if not pretes:
        return
    destinataires = Membre.objects.filter(is_active=True, est_porte_parole=True) or \
        Membre.objects.filter(is_active=True, est_president=True)
    for m in destinataires:
        programmer(m, f"{pretes} question(s) prête(s) à envoyer au syndic", "envoi_hebdo", {"nb": pretes})


def tableau_de_bord():
    envoyees = Question.objects.exclude(numero="")
    reponses = Echange.objects.filter(type=Echange.REPONSE, question__envoyee_le__isnull=False)
    delai = reponses.annotate(d=F("le") - F("question__envoyee_le")).aggregate(m=Avg("d"))["m"]
    ouvertes = list(envoyees.filter(statut=Question.ENVOYEE))
    return {"ouvertes": len(ouvertes), "en_retard": sum(q.en_retard() for q in ouvertes),
            "repondues": envoyees.filter(statut__in=[Question.REPONDUE, Question.CLOSE]).count(),
            "delai_moyen_jours": round(delai.total_seconds() / 86400, 1) if delai else None}
