from datetime import timedelta

import pytest
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Membre
from apps.discussions.models import Discussion, Dossier, Message
from apps.residence.models import Reglages
from apps.reunions import services as reu
from apps.reunions.models import Reunion, Saisie
from apps.suivi import services as suivi
from apps.suivi.models import Action, Attendu, Sujet
from apps.syndic.models import Question
from apps.votes import services as votes
from apps.votes.services import RegleNonRespectee


@pytest.fixture
def membres():
    r = Reglages.actuels()
    r.nom_affiche, r.email_public, r.email_syndic = "CS Test", "cs@app.fr", "gestion@syndic.fr"
    r.save()
    ms = [Membre.objects.create_user(f"m{i}@ex.fr", prenom=p, premiere_connexion_faite=True)
          for i, p in enumerate(["Martine", "Gérard", "Annie"])]
    ms[1].est_porte_parole = True
    ms[1].save()
    return ms


def accord_de_tous(prop, membres):
    for m in membres:
        votes.voter(prop, m, "accord")
    return votes.cloturer(prop)


def test_dossier_recoit_les_etapes_de_son_modele(membres):
    d = Dossier.objects.create(titre="Toiture", modele="travaux")
    assert [p["nom"] for p in d.phases][:3] == ["Constat", "Devis", "Décidé"]
    assert d.nom_phase == "Constat"
    assert Attendu.objects.filter(dossier=d, phase=0).count() == 2


def test_passer_a_decide_exige_un_vote_adopte(membres):
    d = Dossier.objects.create(titre="Toiture", modele="travaux")
    suivi.phase_suivante(d, membres[0])
    assert d.nom_phase == "Devis"
    with pytest.raises(RegleNonRespectee):
        suivi.phase_suivante(d, membres[0])
    disc = Discussion.objects.create(titre="Choix", dossier=d, auteur=membres[0])
    prop = votes.ouvrir(disc, membres[0], "Choisir l'entreprise A", "Devis A", "consentement",
                        echeance=timezone.now() + timedelta(days=3))
    accord_de_tous(prop, membres)
    suivi.phase_suivante(d, membres[0])
    assert d.nom_phase == "Décidé"


def test_pages_suivi(client, membres):
    d = Dossier.objects.create(titre="Toiture", modele="travaux")
    client.force_login(membres[0])
    for vue in ("trier", "dossiers", "actions"):
        assert client.get(reverse("suivi") + f"?vue={vue}").status_code == 200
    page = client.get(d.get_absolute_url()).content.decode()
    assert "Photos du désordre" in page and "Passer à l'étape « Devis »" in page
    a = d.attendus.first()
    client.post(d.get_absolute_url(), {"action": "cocher", "attendu": a.pk})
    a.refresh_from_db()
    assert a.fait_le and a.fait_par == membres[0]
    assert client.get(reverse("echeancier")).status_code == 200
    assert client.get(reverse("dossiers_ag")).status_code == 200


def test_message_a_traiter_et_tri(client, membres):
    d = Dossier.objects.create(titre="Parking")
    disc = Discussion.objects.create(titre="Divers", dossier=d, auteur=membres[0])
    m = Message.objects.create(discussion=disc, auteur=membres[1], texte="La barrière du parking est cassée")
    client.force_login(membres[0])
    client.post(reverse("a_traiter_message", args=[m.pk]))
    s = Sujet.objects.get()
    assert s.statut == "a_trier" and s.message == m
    client.post(reverse("sujet", args=[s.pk]), {"action": "classer", "motif": ""})
    s.refresh_from_db()
    assert s.statut == "a_trier"  # motif obligatoire
    client.post(reverse("sujet", args=[s.pk]), {"action": "ranger", "dossier": d.pk})
    s.refresh_from_db()
    assert s.statut == "rattache" and s.dossier == d


def test_signalement_avec_photo(client, membres, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    client.force_login(membres[2])
    photo = SimpleUploadedFile("fuite.jpg", b"\xff\xd8\xff\xe0" + b"0" * 100, content_type="image/jpeg")
    client.post(reverse("signaler"), {"titre": "Fuite au garage", "lieu": "Sous-sol", "photo": photo})
    s = Sujet.objects.get()
    assert s.source == "signalement" and s.photo


def test_rappels_d_echeance(membres):
    a = Action.objects.create(titre="Appeler le plombier", porteur=membres[0],
                              echeance=timezone.localdate() + timedelta(days=6))
    suivi.rappels_echeances()
    a.refresh_from_db()
    assert a.rappel_7j and not a.rappel_1j and len(mail.outbox) == 1
    suivi.rappels_echeances()
    assert len(mail.outbox) == 1


def test_calendrier_ics(client, membres):
    Action.objects.create(titre="Relever les compteurs", porteur=membres[0],
                          echeance=timezone.localdate() + timedelta(days=3))
    client.force_login(membres[0])
    client.post(reverse("echeancier"))
    membres[0].refresh_from_db()
    client.logout()
    r = client.get(reverse("calendrier", args=[membres[0].jeton_calendrier]))
    assert r.status_code == 200 and b"Relever les compteurs" in r.content and b"BEGIN:VEVENT" in r.content
    assert client.get(reverse("calendrier", args=["x" * 32])).status_code == 404


def test_reunion_de_bout_en_bout(client, membres):
    d = Dossier.objects.create(titre="Ascenseur", modele="travaux")
    r = Reunion.objects.create(date=timezone.now() + timedelta(days=10), avec_syndic=True, cree_par=membres[0])
    assert r.avec_syndic
    client.force_login(membres[0])
    client.post(r.get_absolute_url(), {"action": "point", "titre": "Pannes d'ascenseur", "duree": "15",
                                       "objectif": "discussion", "dossier": d.pk, "pour_syndic": "1"})
    client.post(r.get_absolute_url(), {"action": "point", "titre": "Budget", "duree": "10"})
    assert r.points.count() == 2
    client.post(r.get_absolute_url(), {"action": "soumettre"})
    r.refresh_from_db()
    assert r.statut == Reunion.ODJ_VALIDATION
    # Changer l'ordre du jour pendant la validation relance la validation avec le nouveau texte
    ancienne = r.odj_validation
    votes.voter(ancienne, membres[2], "accord")
    reu.ajouter_point(r, "Questions diverses", membres[0])
    r.refresh_from_db()
    assert r.odj_validation != ancienne and "Questions diverses" in r.odj_validation.texte
    accord_de_tous(r.odj_validation, membres)
    r.refresh_from_db()
    assert r.statut == Reunion.ODJ_VALIDE
    # Seul le porte-parole envoie l'ordre du jour au syndic
    with pytest.raises(RegleNonRespectee):
        reu.envoyer_odj(r, membres[0])
    mail.outbox.clear()
    reu.envoyer_odj(r, membres[1])
    assert mail.outbox[-1].to == ["gestion@syndic.fr"] and "Pannes d'ascenseur" in mail.outbox[-1].body
    assert "Budget" not in mail.outbox[-1].body  # le syndic ne reçoit que ses points

    # Séance
    client.post(r.get_absolute_url(), {"action": "demarrer"})
    r.refresh_from_db()
    assert r.statut == Reunion.EN_COURS
    page = client.get(reverse("seance", args=[r.pk])).content.decode()
    assert "Pannes d&#x27;ascenseur" in page or "Pannes d'ascenseur" in page
    url = reverse("seance", args=[r.pk])
    client.post(url, {"action": "noter", "type": Saisie.ACTION, "texte": "Demander le contrat d'entretien",
                      "porteur": membres[2].pk, "echeance": (timezone.localdate() + timedelta(days=14)).isoformat()})
    client.post(url, {"action": "noter", "type": Saisie.ENGAGEMENT, "texte": "Le syndic envoie le rapport du technicien"})
    client.post(url, {"action": "noter", "type": Saisie.PARKING, "texte": "Repeindre le hall"})
    client.post(url, {"action": "prolonger"})
    assert r.points.first().prolongations == 1
    client.post(url, {"action": "suivant"})
    client.post(url, {"action": "reporter"})
    client.post(url, {"action": "terminer"})
    r.refresh_from_db()
    assert r.statut == Reunion.TERMINEE
    assert Action.objects.get().porteur == membres[2]
    assert Question.objects.get().statut == Question.ENVOYEE
    assert Sujet.objects.filter(titre="Repeindre le hall").exists()
    assert Sujet.objects.filter(titre__startswith="Reporté : Budget").exists()

    # Compte rendu (sans notes ni transcription : préparé sans l'assistant)
    cr = reverse("compte_rendu", args=[r.pk])
    client.post(cr, {"action": "rediger"})
    r.refresh_from_db()
    assert "Demander le contrat d'entretien" in r.cr_texte
    client.post(cr, {"action": "soumettre"})
    r.refresh_from_db()
    accord_de_tous(r.cr_validation, membres)
    r.refresh_from_db()
    assert r.statut == Reunion.CR_VALIDE
    reu.envoyer_cr(r, membres[1])
    r.refresh_from_db()
    assert r.statut == Reunion.CR_ENVOYE and "Compte rendu" in mail.outbox[-1].subject


def test_enregistrement_efface_apres_validation(membres, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    r = Reunion.objects.create(date=timezone.now(), cree_par=membres[0])
    reu.ajouter_point(r, "Point unique", membres[0])
    reu.demarrer(r, membres[0])
    assert not reu.enregistrement_autorise(r)
    r.presences.update(present=True, accord_enregistrement=True)
    assert reu.enregistrement_autorise(r)
    r.audio = SimpleUploadedFile("seance.m4a", b"audio")
    r.save()
    chemin = r.audio.path
    with pytest.raises(RegleNonRespectee):
        reu.transcrire(r)  # service pas encore choisi
    reu.terminer(r, membres[0])
    reu.rediger_cr(r, membres[0])
    reu.soumettre_cr(r, membres[0])
    accord_de_tous(r.cr_validation, membres)
    r.refresh_from_db()
    assert r.statut == Reunion.CR_ENVOYE and not r.audio
    import os
    assert not os.path.exists(chemin)
