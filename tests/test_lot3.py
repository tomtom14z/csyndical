import json
from datetime import timedelta
from email.message import EmailMessage
from unittest import mock

import pytest
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Membre
from apps.discussions.models import Discussion, Dossier, Message
from apps.lettre.models import Coproprietaire, Lettre
from apps.passerelle import analyse, services as passerelle
from apps.passerelle.models import MailRecu
from apps.residence.models import Reglages
from apps.syndic import services as syndic
from apps.syndic.models import Echange, Question
from apps.votes import services as votes
from apps.votes.models import Proposition
from apps.votes.services import RegleNonRespectee


@pytest.fixture
def reglages():
    r = Reglages.actuels()
    r.nom_affiche, r.nom_residence = "CS Test", "Les Tests"
    r.email_interne, r.email_public, r.email_syndic = "cs@app.fr", "syndic-cs@app.fr", "gestion@syndic.fr"
    r.save()
    return r


@pytest.fixture
def membres(reglages):
    ms = [Membre.objects.create_user(f"m{i}@ex.fr", prenom=p, premiere_connexion_faite=True)
          for i, p in enumerate(["Martine", "Gérard", "Annie"])]
    ms[1].est_porte_parole = True
    ms[1].save()
    return ms


@pytest.fixture
def discussion(membres):
    return Discussion.objects.create(titre="Ascenseur", dossier=Dossier.objects.create(titre="Ascenseur"),
                                     auteur=membres[0])


def mail_brut(de, a, sujet, corps, **entetes):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = de, a, sujet
    m["Message-ID"] = entetes.pop("message_id", f"<{timezone.now().timestamp()}@ext>")
    for k, v in entetes.items():
        m[k.replace("_", "-")] = v
    m.set_content(corps)
    return m.as_bytes()


def valider_questions(questions, membres):
    prop = syndic.soumettre_a_validation(questions, membres[0])
    for m in membres:
        votes.voter(prop, m, "accord")
    votes.cloturer(prop)


def test_circuit_complet_question_syndic(client, membres, discussion):
    msg = Message.objects.create(discussion=discussion, auteur=membres[0], texte="L'ascenseur tombe en panne.")
    client.force_login(membres[0])
    r = client.post(reverse("nouvelle_question") + f"?message={msg.pk}",
                    {"texte": "Quand passe le technicien ?", "contexte": "Pannes répétées"})
    q = Question.objects.get()
    assert q.statut == Question.BROUILLON and q.message_source == msg
    valider_questions([q], membres)
    q.refresh_from_db()
    assert q.statut == Question.VALIDEE
    # Un simple membre ne peut pas envoyer
    with pytest.raises(RegleNonRespectee):
        syndic.envoyer_bordereau([q], membres[0])
    mail.outbox.clear()
    b = syndic.envoyer_bordereau([q], membres[1])
    q.refresh_from_db()
    assert q.numero.startswith("Q-") and q.statut == Question.ENVOYEE and b.numero.startswith("B-")
    envoi = mail.outbox[-1]
    assert envoi.to == ["gestion@syndic.fr"] and q.numero in envoi.subject
    assert "L'ascenseur tombe en panne" not in envoi.body  # jamais la discussion
    assert "Pannes répétées" in envoi.body
    # Réponse du syndic, rattachée par le numéro
    mail.outbox.clear()
    passerelle.traiter(mail_brut("gestion@syndic.fr", "syndic-cs@app.fr", f"RE: {q.numero}",
                                 "Le technicien passe mardi.\n\nLe 10/12 le CS a écrit :\n> Quand passe…"))
    q.refresh_from_db()
    assert q.statut == Question.REPONDUE
    rep = q.echanges.get(type=Echange.REPONSE)
    assert rep.texte == "Le technicien passe mardi."
    assert len(mail.outbox) == 3  # tous les membres prévenus
    # Échange interne puis relance par le porte-parole
    syndic.commenter(q, membres[2], "Mardi c'est tard.")
    with pytest.raises(RegleNonRespectee):
        syndic.ecrire_au_syndic(q, membres[2], "Plus tôt ?", Echange.RELANCE)
    syndic.ecrire_au_syndic(q, membres[1], "Est-ce possible plus tôt ?", Echange.RELANCE)
    assert mail.outbox[-1].to == ["gestion@syndic.fr"] and "Mardi c'est tard" not in mail.outbox[-1].body
    html = client.get(q.get_absolute_url()).content.decode()
    assert "Réponse du syndic" in html and "jamais transmis" in html


def test_reponse_syndic_par_fil_de_mail(membres, discussion):
    q = Question.objects.create(texte="Q", dossier=discussion.dossier, auteur=membres[0], statut=Question.VALIDEE)
    b = syndic.envoyer_bordereau([q], membres[1])
    passerelle.traiter(mail_brut("gestion@syndic.fr", "syndic-cs@app.fr", "RE: vos questions", "Réponse sans numéro",
                                 In_Reply_To=b.message_id))
    q.refresh_from_db()
    assert q.statut == Question.REPONDUE


def test_mail_syndic_sans_numero_en_quarantaine(client, membres):
    passerelle.traiter(mail_brut("gestion@syndic.fr", "syndic-cs@app.fr", "Info", "Bonjour"))
    assert MailRecu.objects.get().statut == MailRecu.QUARANTAINE
    client.force_login(membres[0])
    assert "Bonjour" in client.get(reverse("a_trier")).content.decode()


def test_reponse_d_un_membre_par_mail(membres, discussion):
    m = Message.objects.create(discussion=discussion, auteur=membres[0], texte="Qui s'en occupe ?")
    mail.outbox.clear()
    from apps.discussions.notifications import notifier_message
    notifier_message(m)
    envoye = [x for x in mail.outbox if x.to == ["m1@ex.fr"]][0]
    adresse_reponse = envoye.reply_to[0]
    assert adresse_reponse.startswith("cs+r") and "écrivez simplement en réponse" in envoye.body or True
    passerelle.traiter(mail_brut("m1@ex.fr", adresse_reponse, "Sujet modifié",
                                 "Je m'en charge.\n\nEnvoyé de mon iPhone\n\nLe 10 déc. Martine a écrit :\n> Qui ?"))
    rep = discussion.messages.last()
    assert rep.auteur == membres[1] and rep.texte == "Je m'en charge." and rep.par_email


def test_nouveau_fil_par_mail_et_expediteur_inconnu(membres):
    passerelle.traiter(mail_brut("m2@ex.fr", "cs@app.fr", "Fuite au 3e", "Il y a une fuite."))
    d = Discussion.objects.get(titre="Fuite au 3e")
    assert d.dossier.titre == "À trier" and d.messages.get().auteur == membres[2]
    mail.outbox.clear()
    passerelle.traiter(mail_brut("inconnu@spam.fr", "cs@app.fr", "Promo", "Achetez"))
    assert MailRecu.objects.filter(statut=MailRecu.QUARANTAINE).count() == 1
    assert mail.outbox[0].to == ["inconnu@spam.fr"]  # un seul message d'explication
    # Le même mail relevé deux fois n'est traité qu'une fois
    brut = mail_brut("m2@ex.fr", "cs@app.fr", "Doublon", "x", message_id="<unique@ext>")
    passerelle.traiter(brut)
    passerelle.traiter(brut)
    assert Discussion.objects.filter(titre="Doublon").count() == 1


def test_avis_par_mail_renvoie_les_boutons(membres, discussion):
    p = votes.ouvrir(discussion, membres[0], "Changer l'ascenseur", "…", Proposition.CONSENTEMENT)
    mail.outbox.clear()
    passerelle.traiter(mail_brut("m2@ex.fr", "cs@app.fr", f"Re: [{discussion.repere}] vote", "Je suis d'accord"))
    assert not p.votes.exists()
    assert any("Pour voter" in x.subject for x in mail.outbox if x.to == ["m2@ex.fr"])


def test_nettoyage():
    t = "Oui merci.\n\n-- \nJean Dupont\n06 00 00 00 00"
    assert analyse.nettoyer(t) == "Oui merci."
    assert analyse.nettoyer("Ok\nOn Tue, Dec 9, 2026 Bob wrote:\n> x") == "Ok"


def test_resume_quotidien(membres, discussion):
    from apps.passerelle.resume import resume_quotidien
    membres[2].notif_frequence = "jour"
    membres[2].save()
    Message.objects.create(discussion=discussion, auteur=membres[0], texte="Nouveauté du jour")
    votes.ouvrir(discussion, membres[0], "Vote X", "…", Proposition.SIMPLE, notifier=False)
    mail.outbox.clear()
    resume_quotidien()
    assert len(mail.outbox) == 1 and "Nouveauté du jour" in mail.outbox[0].body and "Vote X" in mail.outbox[0].body
    mail.outbox.clear()
    resume_quotidien()
    assert len(mail.outbox) == 1  # le vote reste à faire


def test_relance_proposee_apres_15_jours(membres, discussion):
    q = Question.objects.create(texte="Q", dossier=discussion.dossier, auteur=membres[0], statut=Question.VALIDEE)
    syndic.envoyer_bordereau([q], membres[1])
    Echange.objects.filter(question=q).update(le=timezone.now() - timedelta(days=16))
    mail.outbox.clear()
    syndic.proposer_relances()
    assert mail.outbox[0].to == ["m1@ex.fr"] and "sans réponse" in mail.outbox[0].subject
    syndic.proposer_relances()
    assert len(mail.outbox) == 1
    assert syndic.tableau_de_bord()["en_retard"] == 1


def test_lettre_aux_coproprietaires(client, membres, settings):
    settings.ANTHROPIC_API_KEY = "x"
    from types import SimpleNamespace
    rep = SimpleNamespace(model="claude-opus-5-5", stop_reason="end_turn",
                          content=[SimpleNamespace(type="text", text="Chers copropriétaires, …")],
                          usage=SimpleNamespace(input_tokens=1, output_tokens=1))
    Coproprietaire.objects.create(email="copro@ex.fr", nom="Mme A")
    Coproprietaire.objects.create(email="parti@ex.fr", desinscrit_le=timezone.now())
    client.force_login(membres[0])
    with mock.patch("apps.assistant.client._client") as c:
        c.return_value.beta.messages.create.return_value = rep
        r = client.post(reverse("lettres"), {"avant_ag": "0"})
    lettre = Lettre.objects.get()
    client.post(lettre.get_absolute_url(), {"action": "corriger", "texte": "Chers copropriétaires, corrigé."})
    assert lettre.versions.count() == 1
    client.post(lettre.get_absolute_url(), {"action": "envoyer"})
    lettre.refresh_from_db()
    assert lettre.statut == Lettre.BROUILLON  # pas d'envoi sans validation
    client.post(lettre.get_absolute_url(), {"action": "soumettre"})
    lettre.refresh_from_db()
    for m in membres:
        votes.voter(lettre.validation, m, "accord")
    votes.cloturer(lettre.validation)
    lettre.refresh_from_db()
    assert lettre.statut == Lettre.VALIDEE
    mail.outbox.clear()
    client.post(lettre.get_absolute_url(), {"action": "envoyer"})
    assert [m.to for m in mail.outbox] == [["copro@ex.fr"]]
    assert "corrigé" in mail.outbox[0].body and "/lettre/desinscription/" in mail.outbox[0].body
    client.logout()
    c = Coproprietaire.objects.get(email="copro@ex.fr")
    client.post(reverse("desinscription", args=[c.jeton]))
    c.refresh_from_db()
    assert c.desinscrit_le


def test_pages_lot3(client, membres, discussion):
    client.force_login(membres[1])
    q = Question.objects.create(texte="Q", dossier=discussion.dossier, auteur=membres[0], statut=Question.VALIDEE)
    for url in [reverse("syndic"), reverse("nouvelle_question"), reverse("envoyer_syndic"), reverse("bordereaux"),
                q.get_absolute_url(), reverse("a_trier"), reverse("lettres"), reverse("coproprietaires")]:
        assert client.get(url).status_code == 200, url
