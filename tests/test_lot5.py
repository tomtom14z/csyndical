import json
from datetime import date, datetime, time, timedelta
from unittest import mock

import pytest
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Membre
from apps.contrats import services as contrats
from apps.contrats.models import Contrat, ajouter_mois
from apps.discussions.models import Discussion, Dossier, Message
from apps.discussions.notifications import notifier_message
from apps.notifications import services as notifs
from apps.notifications.models import Abonnement, Notification
from apps.residence.models import Reglages
from apps.suivi import ag
from apps.syndic.models import Echange, Question
from apps.votes import services as votes

ABO = {"endpoint": "https://push.example.org/abc", "keys": {"p256dh": "cle", "auth": "secret"}}


@pytest.fixture
def membres(settings):
    settings.VAPID_PUBLIC_KEY, settings.VAPID_PRIVATE_KEY = notifs.generer_cles()
    r = Reglages.actuels()
    r.nom_affiche, r.email_syndic = "CS Test", "gestion@syndic.fr"
    r.heures_calmes_debut = r.heures_calmes_fin = time(0, 0)  # pas d'heures calmes, sauf test dédié
    r.save()
    return [Membre.objects.create_user(f"m{i}@ex.fr", prenom=p, premiere_connexion_faite=True)
            for i, p in enumerate(["Martine", "Gérard", "Annie"])]


@pytest.fixture
def discussion(membres):
    return Discussion.objects.create(titre="Ascenseur", dossier=Dossier.objects.create(titre="Ascenseur"),
                                     auteur=membres[0])


def test_cles_vapid():
    publique, privee = notifs.generer_cles()
    assert len(publique) == 87 and len(privee) == 43


def test_abonnement_par_la_page(client, membres):
    client.force_login(membres[0])
    assert "Recevoir les notifications ici" in client.get(reverse("reglages")).content.decode()
    r = client.post(reverse("push_abonner"), json.dumps(ABO), content_type="application/json")
    assert r.status_code == 200 and Abonnement.objects.get().membre == membres[0]
    r = client.post(reverse("push_abonner"), json.dumps({"endpoint": "http://x"}), content_type="application/json")
    assert r.status_code == 400


def test_telephone_seulement_pas_d_email(membres, discussion):
    m = membres[1]
    m.notif_canal = "telephone"
    m.save()
    notifs.abonner(m, ABO)
    with mock.patch("pywebpush.webpush") as wp:
        notifier_message(Message.objects.create(discussion=discussion, auteur=membres[0], texte="Bonjour"))
    assert wp.call_count == 1
    donnees = json.loads(wp.call_args.args[1])
    assert "Martine" in donnees["texte"] and donnees["url"].startswith("/notifications/")
    assert [e.to for e in mail.outbox] == [["m0@ex.fr"]] or all(e.to != ["m1@ex.fr"] for e in mail.outbox)


def test_les_deux_email_de_rattrapage_si_pas_ouverte(client, membres, discussion):
    m = membres[1]
    m.notif_canal = "les_deux"
    m.save()
    notifs.abonner(m, ABO)
    with mock.patch("pywebpush.webpush"):
        prop = votes.ouvrir(discussion, membres[0], "Changer la porte", "Devis joint", "consentement")
    assert not [e for e in mail.outbox if e.to == ["m1@ex.fr"]]
    n = Notification.objects.get(membre=m)
    # Ouverte : pas d'email
    client.force_login(m)
    r = client.get(reverse("notification_ouverte", args=[n.pk]))
    assert r.url == reverse("proposition", args=[prop.pk])
    Notification.objects.filter(pk=n.pk).update(email_avant=timezone.now() - timedelta(minutes=1))
    notifs.traiter_en_attente()
    assert not [e for e in mail.outbox if e.to == ["m1@ex.fr"]]
    # Pas ouverte au bout de 2 h : l'email part
    with mock.patch("pywebpush.webpush"):
        votes.ouvrir(discussion, membres[0], "Autre sujet", "Texte", "consentement")
    n2 = Notification.objects.filter(membre=m).first()
    Notification.objects.filter(pk=n2.pk).update(email_avant=timezone.now() - timedelta(minutes=1))
    notifs.traiter_en_attente()
    assert len([e for e in mail.outbox if e.to == ["m1@ex.fr"]]) == 1


def test_appareil_perdu_email_de_secours_et_avertissement(membres, discussion):
    from pywebpush import WebPushException

    m = membres[1]
    m.notif_canal = "telephone"
    m.save()
    notifs.abonner(m, ABO)
    erreur = WebPushException("parti", response=mock.Mock(status_code=410))
    with mock.patch("pywebpush.webpush", side_effect=erreur):
        votes.ouvrir(discussion, membres[0], "Changer la porte", "Devis joint", "consentement")
    assert not Abonnement.objects.get().actif
    a_m1 = [e.subject for e in mail.outbox if e.to == ["m1@ex.fr"]]
    assert any("Votre avis est attendu" in s for s in a_m1)
    assert any("ne marchent pas" in s for s in a_m1)
    m.refresh_from_db()
    assert m.push_secours_averti


def test_heures_calmes():
    r = Reglages.actuels()
    r.heures_calmes_debut, r.heures_calmes_fin = time(21, 0), time(8, 0)
    r.save()
    soir = timezone.make_aware(datetime(2026, 12, 10, 22, 30))
    assert timezone.localtime(notifs.apres_heures_calmes(soir)) == timezone.make_aware(datetime(2026, 12, 11, 8, 0))
    midi = timezone.make_aware(datetime(2026, 12, 10, 12, 0))
    assert notifs.apres_heures_calmes(midi) == midi


def test_contrat_alertes_et_reconduction(client, membres):
    aujourd_hui = timezone.localdate()
    c = Contrat.objects.create(objet="Entretien ascenseur", echeance=ajouter_mois(aujourd_hui, 4), preavis_mois=3,
                               montant_annuel=2400)
    assert c.limite_resiliation == ajouter_mois(aujourd_hui, 1)
    contrats.alertes_contrats()
    c.refresh_from_db()
    assert c.alerte_90j and not c.alerte_30j and len(mail.outbox) == 3
    contrats.alertes_contrats()
    assert len(mail.outbox) == 3
    # Passé l'échéance, il est reconduit d'un an
    Contrat.objects.filter(pk=c.pk).update(echeance=aujourd_hui - timedelta(days=1))
    contrats.alertes_contrats()
    c.refresh_from_db()
    assert c.echeance == ajouter_mois(aujourd_hui - timedelta(days=1), 12) and not c.alerte_90j
    # Pages et hausse de prix
    client.force_login(membres[0])
    client.post(reverse("modifier_contrat", args=[c.pk]), {
        "objet": "Entretien ascenseur", "echeance": c.echeance.isoformat(), "reconduction_tacite": "1",
        "preavis_mois": "3", "montant_annuel": "2 520,00", "duree_mois": "12"})
    c.refresh_from_db()
    assert c.montant_annuel == 2520 and contrats.hausse(c) is None  # premier prix connu : 2520
    page = client.get(c.get_absolute_url()).content.decode()
    assert "se renouvelle tout seul" in page
    assert client.get(reverse("contrats")).status_code == 200
    assert client.get(reverse("ajouter_contrat")).status_code == 200


def test_ajouter_mois():
    assert ajouter_mois(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert ajouter_mois(date(2026, 3, 15), -3) == date(2025, 12, 15)


def test_tableau_syndic_et_ag(client, membres, discussion, settings):
    settings.ANTHROPIC_API_KEY = "x"
    q = Question.objects.create(numero="Q-2026-001", texte="Quand ?", dossier=discussion.dossier, auteur=membres[0],
                                statut=Question.REPONDUE, envoyee_le=timezone.now() - timedelta(days=10))
    Echange.objects.create(question=q, type=Echange.REPONSE, texte="Mardi", le=timezone.now() - timedelta(days=4))
    q2 = Question.objects.create(numero="Q-2026-002", texte="Et le toit ?", dossier=discussion.dossier,
                                 auteur=membres[0], statut=Question.ENVOYEE, envoyee_le=timezone.now() - timedelta(days=20))
    Echange.objects.create(question=q2, type=Echange.QUESTION, texte="Et le toit ?", le=q2.envoyee_le)
    s = ag.statistiques_syndic()
    assert s["envoyees"] == 2 and s["repondues"] == 1 and s["delai_moyen"] == 6
    assert len(s["en_retard"]) == 1
    client.force_login(membres[0])
    assert "Q-2026-002" in client.get(reverse("tableau_syndic")).content.decode()
    assert client.get(reverse("dossiers_ag")).status_code == 200
    assert "Bilan du conseil syndical" in client.get(reverse("dossiers_ag") + "?imprimer=1").content.decode()
    with mock.patch("apps.assistant.client._client") as cl:
        rep = cl.return_value.beta.messages.create.return_value
        rep.content = [mock.Mock(type="text", text="Rapport du conseil syndical.")]
        rep.stop_reason, rep.model = "end_turn", "claude-opus-5-5"
        rep.usage = mock.Mock(input_tokens=1000, output_tokens=500, cache_read_input_tokens=0,
                              cache_creation_input_tokens=0)
        client.post(reverse("dossiers_ag"), {"action": "rapport"})
        consigne = cl.return_value.beta.messages.create.call_args.kwargs["messages"][0]["content"][0]["text"]
    assert "Q-2026-002" in consigne
    assert "Rapport du conseil syndical." in client.get(reverse("dossiers_ag") + "?imprimer=1").content.decode()
