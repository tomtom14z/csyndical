import json
from unittest import mock

import httpx
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.accounts.models import Membre
from apps.assistant import client as ia
from apps.assistant import local
from apps.assistant.models import RequeteIA
from apps.devis.models import Devis
from apps.discussions.models import Discussion, Dossier, Message
from apps.residence.models import Reglages

from .test_lot2 import FICHE, PDF, fausse_reponse


@pytest.fixture
def membres(settings):
    settings.ASSISTANT_PAYANT_SANS_CONFIRMATION = False
    settings.ASSISTANT_LOCAL_URL, settings.ASSISTANT_LOCAL_MODELE = "http://mac-mini:11434", "modele-test"
    settings.ANTHROPIC_API_KEY = "cle"
    ms = [Membre.objects.create_user(f"m{i}@ex.fr", prenom=p, premiere_connexion_faite=True)
          for i, p in enumerate(["Martine", "Gérard"])]
    ms[0].est_admin_technique = True
    ms[0].save()
    return ms


@pytest.fixture
def discussion(membres):
    return Discussion.objects.create(titre="Fuite", dossier=Dossier.objects.create(titre="Toiture"), auteur=membres[0])


def reponse_locale(texte):
    r = mock.Mock(status_code=200)
    r.json.return_value = {"model": "modele-test", "message": {"role": "assistant", "content": texte},
                           "prompt_eval_count": 1200, "eval_count": 300}
    return r


def test_le_modele_local_est_essaye_d_abord_et_gratuit(client, membres, discussion):
    client.force_login(membres[1])
    with mock.patch("httpx.post", return_value=reponse_locale(json.dumps(FICHE))) as post, \
            mock.patch.object(ia, "_client") as payant:
        client.post(reverse("ajouter_devis"), {"discussion": discussion.pk, "type": "devis",
                                               "fichier": SimpleUploadedFile("devis.pdf", PDF, "application/pdf")})
    assert not payant.called
    corps = post.call_args.kwargs["json"]
    assert post.call_args.args[0] == "http://mac-mini:11434/api/chat"
    assert corps["model"] == "modele-test" and corps["format"]["type"] == "object" and not corps["stream"]
    assert "Document" in corps["messages"][1]["content"]  # le PDF est converti en texte
    assert str(Devis.objects.get().montant_ttc) == "8940.00"
    r = RequeteIA.objects.get()
    assert r.modele.startswith("local") and r.cout_eur == 0 and r.jetons_entree == 1200


def test_panne_du_modele_local_pas_de_bascule_sans_accord(membres, discussion):
    from apps.assistant.fonctions import resumer

    Message.objects.create(discussion=discussion, auteur=membres[0], texte="Il pleut dans le hall.")
    with mock.patch("httpx.post", side_effect=httpx.ConnectError("refus")), \
            mock.patch.object(ia, "_client") as payant:
        resumer(discussion_id=discussion.pk, membre_id=membres[0].pk)
    assert not payant.called
    dernier = discussion.messages.last()
    assert "modèle local ne répond pas" in dernier.texte and "modèle payant" in dernier.texte


def test_passage_au_payant_confirme_tache_par_tache(client, membres, discussion):
    client.force_login(membres[1])
    assert client.get(reverse("tache_assistant", args=["resume"])).status_code == 404  # pas administrateur
    client.force_login(membres[0])
    page = client.get(reverse("journal_ia")).content.decode()
    assert "Modèle local, gratuit" in page
    assert "Je confirme" in client.get(reverse("tache_assistant", args=["resume"])).content.decode()
    client.post(reverse("tache_assistant", args=["resume"]))
    assert Reglages.actuels().taches_payantes == ["resume"]
    assert ia.fournisseur("resume") == "payant" and ia.fournisseur("comparatif") == "local"
    with mock.patch.object(ia, "_client") as payant, mock.patch("httpx.post") as post:
        payant.return_value.beta.messages.create.return_value = fausse_reponse("Résumé.")
        ia.appeler("resume", [{"type": "text", "text": "x"}])
    assert payant.called and not post.called
    client.post(reverse("tache_assistant", args=["resume"]))  # retour au local
    assert Reglages.actuels().taches_payantes == []


def test_sans_modele_local_ni_accord(settings, membres):
    settings.ASSISTANT_LOCAL_URL = ""
    with pytest.raises(ia.AssistantIndisponible, match="Aucun modèle local"):
        ia.appeler("resume", [{"type": "text", "text": "x"}])


def test_demande_trop_longue_coupee(settings):
    settings.ASSISTANT_LOCAL_CONTEXTE = 4096
    corps, coupe = local.preparer("Consignes", [{"type": "text", "text": "a" * 50_000}])
    assert coupe and len(corps["messages"][1]["content"]) < 10_000
