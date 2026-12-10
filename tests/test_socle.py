import re
from datetime import timedelta

import pytest
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import JetonConnexion, Membre
from apps.discussions.models import Discussion, Dossier, Message
from apps.votes import services
from apps.votes.models import Decision, Proposition, Vote
from apps.votes.services import RegleNonRespectee


@pytest.fixture
def membres():
    return [Membre.objects.create_user(f"m{i}@ex.fr", prenom=p, premiere_connexion_faite=True)
            for i, p in enumerate(["Martine", "Gérard", "Annie", "Jean", "Paul"])]


@pytest.fixture
def discussion(membres):
    dossier = Dossier.objects.create(titre="Toiture")
    return Discussion.objects.create(titre="Fuite bâtiment B", dossier=dossier, auteur=membres[0])


def ouvrir(discussion, auteur, procedure=Proposition.CONSENTEMENT, **kw):
    return services.ouvrir(discussion, auteur, "Second devis", "Demander un second devis", procedure, **kw)


# --- Connexion -------------------------------------------------------------

def test_connexion_par_lien_magique(client, membres):
    r = client.post(reverse("connexion"), {"action": "lien", "email": "M0@ex.fr"})
    assert "Regardez vos emails" in r.content.decode()
    assert len(mail.outbox) == 1
    lien = re.search(r"/connexion/lien/([^/]+)/", mail.outbox[0].body).group(1)
    assert client.get(reverse("lien_magique", args=[lien])).status_code == 200  # page « Entrer »
    r = client.post(reverse("lien_magique", args=[lien]))
    assert r.url == reverse("accueil")
    # Usage unique
    client.logout()
    r = client.post(reverse("lien_magique", args=[lien]))
    assert r.url == reverse("connexion")


def test_connexion_par_code(client, membres):
    client.post(reverse("connexion"), {"action": "lien", "email": "m1@ex.fr"})
    code = re.search(r"code dans l'appli : (\d{6})", mail.outbox[0].body).group(1)
    r = client.post(reverse("connexion"), {"action": "code", "email": "m1@ex.fr", "code": "000000" if code != "000000" else "111111"})
    assert r.status_code == 200
    r = client.post(reverse("connexion"), {"action": "code", "email": "m1@ex.fr", "code": code})
    assert r.url == reverse("accueil")


def test_adresse_inconnue_ne_revele_rien(client, membres):
    r = client.post(reverse("connexion"), {"action": "lien", "email": "inconnu@ex.fr"})
    assert "Regardez vos emails" in r.content.decode()
    assert len(mail.outbox) == 0


def test_code_bloque_apres_5_essais(membres):
    j, _, code = JetonConnexion.creer(membres[0])
    for _ in range(5):
        assert JetonConnexion.depuis_code(membres[0], "999999" if code != "999999" else "888888") is None
    assert JetonConnexion.depuis_code(membres[0], code) is None


def test_pages_protegees(client):
    assert client.get(reverse("accueil")).status_code == 302
    assert client.get(reverse("aide")).status_code == 200


def test_premiere_connexion_et_reglages(client, membres):
    m = membres[0]
    m.premiere_connexion_faite = False
    m.save()
    client.force_login(m)
    r = client.post(reverse("bienvenue"), {"taille_texte": "normale", "notif_canal": "les_deux", "notif_frequence": "votes"})
    m.refresh_from_db()
    assert (m.taille_texte, m.notif_canal, m.notif_frequence, m.premiere_connexion_faite) == ("normale", "les_deux", "votes", True)
    client.post(reverse("reglages"), {"affichage": "complet"})
    m.refresh_from_db()
    assert m.affichage == "complet"
    assert 'aff-complet' in client.get(reverse("accueil")).content.decode()


# --- Discussions -------------------------------------------------------------

def test_nouvelle_discussion_et_message(client, membres):
    client.force_login(membres[0])
    r = client.post(reverse("nouvelle_discussion"), {"titre": "Ascenseur en panne", "nouveau_dossier": "Ascenseur",
                                                     "texte": "Il est bloqué au 3e. https://youtu.be/dQw4w9WgXcQ"})
    d = Discussion.objects.get()
    assert r.url == d.get_absolute_url()
    assert d.dossier.titre == "Ascenseur"
    assert d.messages.get().videos_youtube() == ["dQw4w9WgXcQ"]
    # Les autres membres sont prévenus (fréquence « à chaque message » par défaut).
    assert len(mail.outbox) == 4
    assert mail.outbox[0].subject.startswith("[Ascenseur] Martine : Il est bloqué")
    assert f"[CS-{d.pk}]" in mail.outbox[0].subject
    # Non lu pour les autres, lu pour l'auteur.
    assert d.non_lus_pour(membres[1]) == 1 and d.non_lus_pour(membres[0]) == 0
    r = client.get(d.get_absolute_url())
    assert "youtube-nocookie.com/embed/dQw4w9WgXcQ" in r.content.decode()


def test_message_modifie_et_retire(client, discussion, membres):
    m = Message.objects.create(discussion=discussion, auteur=membres[0], texte="Bonjour")
    client.force_login(membres[0])
    client.post(reverse("modifier_message", args=[m.pk]), {"texte": "Bonjour à tous"})
    client.post(reverse("retirer_message", args=[m.pk]))
    m.refresh_from_db()
    assert m.retire and m.revisions.count() == 2
    assert "Message retiré" in client.get(discussion.get_absolute_url()).content.decode()
    # Un autre membre ne peut pas retirer le message.
    client.force_login(membres[1])
    assert client.post(reverse("retirer_message", args=[m.pk])).status_code == 404


def test_piece_jointe_trop_lourde(client, discussion, membres, settings):
    from django.core.files.uploadedfile import SimpleUploadedFile
    settings.TAILLE_MAX_PIECE_JOINTE = 10
    client.force_login(membres[0])
    f = SimpleUploadedFile("devis.pdf", b"x" * 20, content_type="application/pdf")
    r = client.post(discussion.get_absolute_url(), {"texte": "Voici", "pieces": f})
    assert "trop lourd" in r.content.decode()
    assert discussion.messages.count() == 0


def test_recherche(client, discussion, membres):
    Message.objects.create(discussion=discussion, auteur=membres[0], texte="Le couvreur passe jeudi")
    client.force_login(membres[1])
    assert "Fuite bâtiment B" in client.get(reverse("discussions"), {"q": "couvreur"}).content.decode()
    assert "Fuite bâtiment B" not in client.get(reverse("discussions"), {"q": "ascenseur"}).content.decode()


# --- Votes -------------------------------------------------------------------

def test_consentement_adopte(discussion, membres):
    p = ouvrir(discussion, membres[0])
    assert len(mail.outbox) == 5  # tous les membres, avec lien de vote
    for m in membres[:3]:
        services.voter(p, m, "accord")
    services.voter(p, membres[3], "reserve", "Attention au délai")
    p = services.cloturer(p)
    assert p.statut == Proposition.ADOPTEE
    d = Decision.objects.get()
    assert d.numero == f"D-{timezone.now().year}-001" and d.adoptee
    assert d.reserves[0]["motif"] == "Attention au délai"


def test_objection_doit_etre_motivee(discussion, membres):
    p = ouvrir(discussion, membres[0])
    with pytest.raises(RegleNonRespectee):
        services.voter(p, membres[1], "objection", "")
    services.voter(p, membres[1], "objection", "Trop cher")


def test_sans_quorum_pas_adopte(discussion, membres):
    p = ouvrir(discussion, membres[0])
    services.voter(p, membres[0], "accord")
    services.voter(p, membres[1], "accord")
    assert services.cloturer(p).statut == Proposition.SANS_QUORUM  # 2 réponses sur 5, il en faut 3


def test_objection_deux_tours_puis_vote_simple(discussion, membres):
    p = ouvrir(discussion, membres[0])
    for m in membres[:3]:
        services.voter(p, m, "accord")
    services.voter(p, membres[3], "objection", "Pas d'accord")
    p = services.cloturer(p)
    assert p.statut == Proposition.OBJECTION
    p2 = services.amender(p, membres[0], "Second devis (v2)", "Texte amendé")
    assert p2.tour == 2 and p2.version == 2 and p2.votes.count() == 0
    for m in membres[:3]:
        services.voter(p2, m, "accord")
    services.voter(p2, membres[3], "objection", "Toujours pas")
    services.cloturer(p2)
    p3 = Proposition.objects.get(precedente=p2)
    assert p3.procedure == Proposition.SIMPLE and p3.est_ouverte


def test_modification_apres_vote_remet_a_zero(discussion, membres):
    p = ouvrir(discussion, membres[0])
    assert services.amender(p, membres[0], "Titre corrigé", "Texte").pk == p.pk  # pas encore de vote
    services.voter(p, membres[1], "accord")
    p2 = services.amender(p, membres[0], "Titre", "Nouveau texte")
    p.refresh_from_db()
    assert p.statut == Proposition.REMPLACEE and p2.pk != p.pk and p2.votes.count() == 0
    with pytest.raises(RegleNonRespectee):
        services.amender(p2, membres[1], "x", "y")  # pas l'auteur


def test_vote_simple_et_changement_historise(discussion, membres):
    p = ouvrir(discussion, membres[0], Proposition.SIMPLE)
    services.voter(p, membres[0], "contre")
    services.voter(p, membres[0], "pour")
    services.voter(p, membres[1], "pour")
    services.voter(p, membres[2], "contre")
    assert Vote.objects.get(proposition=p, membre=membres[0]).historique.count() == 1
    assert services.cloturer(p).statut == Proposition.ADOPTEE


def test_choix_entre_options(discussion, membres):
    p = ouvrir(discussion, membres[0], Proposition.OPTIONS, options=["Martin", "Durand", "Petit"])
    a, b, c = p.options.all()
    services.voter(p, membres[0], str(a.pk), second_choix=b.pk)
    services.voter(p, membres[1], str(b.pk), second_choix=a.pk)
    services.voter(p, membres[2], str(b.pk))
    p = services.cloturer(p)
    assert p.statut == Proposition.ADOPTEE
    assert p.decision.resultat == "Choix retenu : Durand"


def test_sondage_ne_cree_pas_de_decision(discussion, membres):
    p = ouvrir(discussion, membres[0], Proposition.SONDAGE, options=["Mardi", "Jeudi"])
    services.voter(p, membres[0], str(p.options.first().pk))
    assert services.cloturer(p).statut == Proposition.TERMINEE
    assert not Decision.objects.exists()


def test_delai_minimum_et_urgence_a_deux(discussion, membres):
    with pytest.raises(RegleNonRespectee):
        ouvrir(discussion, membres[0], echeance=timezone.now() + timedelta(hours=10))
    p = ouvrir(discussion, membres[0])
    services.declarer_urgence(p, membres[0], "Fuite active")
    p.refresh_from_db()
    assert not p.urgence  # une seule personne ne suffit pas
    services.declarer_urgence(p, membres[1], "")
    p.refresh_from_db()
    assert p.urgence and p.echeance <= p.ouverte_le + timedelta(hours=48)


def test_vote_par_email_usage_unique(client, discussion, membres):
    p = ouvrir(discussion, membres[0])
    body = [m for m in mail.outbox if m.to == ["m2@ex.fr"]][0].body
    jeton = re.search(r"/v/([^/]+)/\?choix=accord", body).group(1)
    r = client.get(reverse("vote_email", args=[jeton]), {"choix": "accord"})
    assert "Confirmer ma réponse" in r.content.decode()
    assert not Vote.objects.exists()  # ouvrir le lien ne vote pas
    r = client.post(reverse("vote_email", args=[jeton]), {"choix": "accord"})
    assert "votre réponse est enregistrée" in r.content.decode()
    v = Vote.objects.get()
    assert v.membre == membres[2] and v.par_email
    r = client.post(reverse("vote_email", args=[jeton]), {"choix": "objection", "motif": "x"})
    assert "déjà servi" in r.content.decode()


def test_resultats_masques_et_cloture_automatique(client, discussion, membres):
    p = ouvrir(discussion, membres[0], Proposition.SIMPLE)
    services.voter(p, membres[1], "contre")
    client.force_login(membres[0])
    assert "Les réponses" not in client.get(p.get_absolute_url()).content.decode()
    Proposition.objects.filter(pk=p.pk).update(echeance=timezone.now() - timedelta(minutes=1))
    services.cloturer_echeances()
    p.refresh_from_db()
    assert p.statut == Proposition.SANS_QUORUM
    assert "Les réponses" in client.get(p.get_absolute_url()).content.decode()


def test_relances(discussion, membres):
    p = ouvrir(discussion, membres[0])
    services.voter(p, membres[0], "accord")
    mail.outbox.clear()
    Proposition.objects.filter(pk=p.pk).update(echeance=timezone.now() + timedelta(hours=40))
    services.relancer()
    assert len(mail.outbox) == 4 and "Rappel" in mail.outbox[0].subject
    services.relancer()
    assert len(mail.outbox) == 4  # pas deux fois la même relance


def test_vote_dans_l_appli_htmx(client, discussion, membres):
    p = ouvrir(discussion, membres[0])
    client.force_login(membres[1])
    r = client.post(p.get_absolute_url(), {"choix": "objection", "motif": ""}, HTTP_HX_REQUEST="true")
    assert "Expliquez votre opposition" in r.content.decode()
    r = client.post(p.get_absolute_url(), {"choix": "accord"}, HTTP_HX_REQUEST="true")
    assert "Votre réponse est enregistrée" in r.content.decode()


def test_registre_et_export(client, discussion, membres):
    p = ouvrir(discussion, membres[0])
    for m in membres[:3]:
        services.voter(p, m, "accord")
    services.cloturer(p)
    client.force_login(membres[0])
    assert "Second devis" in client.get(reverse("registre")).content.decode()
    d = Decision.objects.get()
    assert client.get(d.get_absolute_url()).status_code == 200
    csv = client.get(reverse("registre"), {"export": "csv"}).content.decode("utf-8-sig")
    assert d.numero in csv
    with pytest.raises(ValueError):
        d.save()  # jamais modifiée


def test_pages_principales_s_affichent(client, discussion, membres):
    client.force_login(membres[0])
    p = ouvrir(discussion, membres[0], Proposition.OPTIONS, options=["A", "B"])
    for nom in ["accueil", "discussions", "nouvelle_discussion", "dossiers", "registre", "menu", "reglages",
                "membres", "aide", "a_voter"]:
        assert client.get(reverse(nom)).status_code == 200, nom
    for url in [discussion.get_absolute_url(), p.get_absolute_url(), reverse("proposer", args=[discussion.pk]),
                reverse("amender", args=[p.pk]), reverse("urgence", args=[p.pk]), reverse("manifest")]:
        assert client.get(url).status_code == 200, url
