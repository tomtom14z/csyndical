import json
from types import SimpleNamespace
from unittest import mock

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.accounts.models import Membre
from apps.assistant import client as ia
from apps.assistant.models import RequeteIA
from apps.devis.models import Devis, Document
from apps.discussions.models import Discussion, Dossier, Message
from apps.residence.models import Reglages

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"

FICHE = {
    "fournisseur": "Couverture Martin", "siret": "12345678900011", "objet": "Réfection des solins",
    "date": "2026-10-06", "validite": "3 mois", "montant_ht": "8127.27", "tva": "812.73", "taux_tva": "10 %",
    "montant_ttc": "8940.00", "acompte": "40 %", "delai": "3 semaines", "garanties": "", "conditions_paiement": "",
    "lignes": [{"libelle": "Solins", "quantite": "1", "montant_ht": "8127.27"}], "calculs_justes": True,
    "points_de_vigilance": ["Assurance décennale non mentionnée : à demander."], "resume": "Devis de toiture.",
}


def fausse_reponse(texte, model="claude-opus-5-5", stop="end_turn"):
    return SimpleNamespace(
        model=model, stop_reason=stop, content=[SimpleNamespace(type="text", text=texte)],
        usage=SimpleNamespace(input_tokens=10000, output_tokens=1000, cache_read_input_tokens=0,
                              cache_creation_input_tokens=0))


@pytest.fixture
def api(settings):
    settings.ANTHROPIC_API_KEY = "test"
    with mock.patch.object(ia, "_client") as c:
        yield c.return_value.beta.messages.create


@pytest.fixture
def membres():
    return [Membre.objects.create_user(f"m{i}@ex.fr", prenom=p, premiere_connexion_faite=True)
            for i, p in enumerate(["Martine", "Gérard", "Annie"])]


@pytest.fixture
def discussion(membres):
    return Discussion.objects.create(titre="Fuite", dossier=Dossier.objects.create(titre="Toiture"), auteur=membres[0])


def test_ajout_devis_analyse_par_assistant(client, membres, discussion, api):
    api.return_value = fausse_reponse(json.dumps(FICHE))
    client.force_login(membres[1])
    r = client.post(reverse("ajouter_devis"), {"discussion": discussion.pk, "type": "devis",
                                               "fichier": SimpleUploadedFile("devis.pdf", PDF, "application/pdf")})
    d = Devis.objects.get()
    assert r.url == d.get_absolute_url()
    assert str(d.prestataire) == "Couverture Martin" and str(d.montant_ttc) == "8940.00"
    assert d.verifie_par is None and d.analyse["points"]
    kw = api.call_args.kwargs
    assert kw["model"] == "claude-opus-5-5" and kw["fallbacks"] == "default"
    assert kw["messages"][0]["content"][0]["type"] == "document"
    msg = discussion.messages.filter(auteur__est_assistant=True).get()
    assert msg.texte.startswith(ia.AVERTISSEMENT) and "8940" in msg.texte
    j = RequeteIA.objects.get()
    assert j.fonction == "analyse_devis" and j.cout_eur > 0 and j.membre == membres[1]
    # Un membre vérifie
    client.post(d.get_absolute_url(), {"action": "verifier"})
    d.refresh_from_db()
    assert d.verifie_par == membres[1]
    assert "Couverture Martin" in client.get(d.get_absolute_url()).content.decode()


def test_assistant_ne_vote_pas_et_ne_compte_pas(membres):
    a = Membre.assistant()
    assert not a.is_active and a.est_assistant
    from apps.votes.services import membres_actifs
    assert a not in membres_actifs()


def test_budget_plafonne(membres, discussion, api, settings):
    r = Reglages.actuels()
    r.budget_ia_mensuel_eur = 1
    r.save()
    RequeteIA.objects.create(fonction="x", cout_eur=2)
    with pytest.raises(ia.AssistantIndisponible):
        ia.appeler("resume", [{"type": "text", "text": "x"}])
    api.assert_not_called()


def test_alerte_budget_80_pourcent(membres, api):
    from django.core import mail
    membres[0].est_admin_technique = True
    membres[0].save()
    r = Reglages.actuels()
    r.budget_ia_mensuel_eur = 1
    r.save()
    RequeteIA.objects.create(fonction="x", cout_eur="0.85")
    api.return_value = fausse_reponse("ok")
    ia.appeler("resume", [{"type": "text", "text": "x"}])
    ia.appeler("resume", [{"type": "text", "text": "x"}]) if ia.depense_du_mois() < 1 else None
    assert sum("80 %" in m.subject for m in mail.outbox) == 1


def test_assistant_desactive(membres, api):
    r = Reglages.actuels()
    r.assistant_actif = False
    r.save()
    with pytest.raises(ia.AssistantIndisponible):
        ia.appeler("resume", [{"type": "text", "text": "x"}])


def test_mention_assistant_et_erreur_publiee(client, membres, discussion, api):
    api.return_value = fausse_reponse("Selon le règlement, page 12, …")
    Document.objects.create(titre="Règlement de copropriété", categorie="reglement", ajoute_par=membres[0],
                            fichier=SimpleUploadedFile("r.pdf", PDF), type_mime="application/pdf",
                            texte="travaux parties communes")
    client.force_login(membres[0])
    client.post(discussion.get_absolute_url(), {"texte": "@assistant qui paie les travaux des parties communes ?"})
    rep = discussion.messages.filter(auteur__est_assistant=True).get()
    assert "page 12" in rep.texte
    assert api.call_args.kwargs["tools"][0]["type"] == "web_search_20260318"
    # Refus : message clair dans la discussion
    api.return_value = fausse_reponse("", stop="refusal")
    client.post(discussion.get_absolute_url(), {"texte": "@assistant autre question"})
    assert discussion.messages.filter(auteur__est_assistant=True).count() == 2
    assert "pas voulu" in discussion.messages.last().texte


def test_resume_et_reperage_questions(client, membres, discussion, api):
    Message.objects.create(discussion=discussion, auteur=membres[0], texte="Le syndic a-t-il relancé le couvreur ?")
    client.force_login(membres[0])
    api.return_value = fausse_reponse("Synthèse : …")
    client.post(reverse("demander_assistant", args=[discussion.pk, "resumer"]))
    api.return_value = fausse_reponse(json.dumps({"questions": [
        {"question": "Avez-vous relancé le couvreur ?", "contexte": "Fuite toiture", "message": 0}]}))
    client.post(reverse("demander_assistant", args=[discussion.pk, "reperer_questions"]))
    textes = list(discussion.messages.filter(auteur__est_assistant=True).values_list("texte", flat=True))
    assert any("Synthèse" in t for t in textes) and any("relancé le couvreur" in t for t in textes)


def test_comparatif_et_soumettre_au_vote(client, membres, discussion, api):
    for nom, ttc in (("Martin", 8940), ("Durand", 9100)):
        from apps.devis.models import Prestataire
        Devis.objects.create(dossier=discussion.dossier, discussion=discussion, ajoute_par=membres[0],
                             prestataire=Prestataire.objects.create(nom=nom), montant_ttc=ttc)
    client.force_login(membres[0])
    r = client.get(reverse("comparer_devis", args=[discussion.dossier.pk]))
    assert "Le moins cher" in r.content.decode() and "Martin" in r.content.decode()
    r = client.get(reverse("soumettre_devis", args=[discussion.dossier.pk]))
    r = client.get(r.url)
    html = r.content.decode()
    assert 'value="Martin (8940.00 € TTC)"' in html and 'value="options" checked' in html


def test_seuils_ag(membres, discussion):
    r = Reglages.actuels()
    r.seuil_consultation_cs, r.seuil_mise_en_concurrence = 1000, 5000
    r.save()
    d = Devis(dossier=discussion.dossier, ajoute_par=membres[0], montant_ttc=6000)
    assert "mise en concurrence" in d.depassements()[0]


def test_bibliotheque_versions_et_recherche(client, membres):
    client.force_login(membres[0])
    client.post(reverse("ajouter_document"), {"titre": "Contrat ascenseur", "categorie": "contrat",
                                              "fichier": SimpleUploadedFile("c.pdf", PDF, "application/pdf")})
    v1 = Document.objects.get()
    client.post(reverse("ajouter_document"), {"remplace": v1.pk, "titre": "Contrat ascenseur 2027",
                                              "fichier": SimpleUploadedFile("c2.pdf", PDF, "application/pdf")})
    html = client.get(reverse("documents"), {"q": "ascenseur"}).content.decode()
    assert "Contrat ascenseur 2027" in html and "Contrat ascenseur</strong>" not in html


def test_pages_lot2(client, membres, discussion):
    client.force_login(membres[0])
    for nom in ["liste_devis", "ajouter_devis", "prestataires", "documents", "ajouter_document", "journal_ia"]:
        assert client.get(reverse(nom)).status_code == 200, nom
