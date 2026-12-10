import json
import mailbox
from email.message import EmailMessage
from types import SimpleNamespace
from unittest import mock

import pytest
from django.core import mail
from django.urls import reverse

from apps.accounts.models import Membre
from apps.devis.models import Document
from apps.discussions.models import Discussion, Dossier, Message
from apps.historique import services
from apps.historique.models import Conversation, DecisionHistorique, Element, Import, Lot, PieceImportee
from apps.residence.models import Reglages
from apps.suivi.models import Sujet
from apps.syndic.models import Question
from apps.votes import services as votes


@pytest.fixture
def membres(settings, tmp_path):
    settings.ANTHROPIC_API_KEY = "x"
    settings.MEDIA_ROOT = tmp_path / "media"
    r = Reglages.actuels()
    r.email_syndic = "gestion@syndic-ex.fr"
    r.save()
    ms = [Membre.objects.create_user(f"m{i}@ex.fr", prenom=p, premiere_connexion_faite=True)
          for i, p in enumerate(["Martine", "Gérard", "Annie"])]
    ms[0].est_admin_technique = True
    ms[0].save()
    return ms


def _mail(de, a, sujet, corps, date, mid, reponse_a=None, pdf=False):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Date"], m["Message-ID"] = de, a, sujet, date, mid
    if reponse_a:
        m["In-Reply-To"] = reponse_a
    m.set_content(corps)
    if pdf:
        m.add_attachment(b"%PDF-1.4 devis", maintype="application", subtype="pdf", filename="devis-toiture.pdf")
    return m


@pytest.fixture
def mbox(tmp_path):
    chemin = tmp_path / "export.mbox"
    boite = mailbox.mbox(str(chemin))
    boite.add(_mail("Thomas <t@ex.fr>", "gestion@syndic-ex.fr", "Fuite toiture", "Bonjour, il pleut dans le hall.",
                    "Mon, 03 Feb 2025 10:00:00 +0100", "<a1@ex>"))
    boite.add(_mail("Syndic <gestion@syndic-ex.fr>", "t@ex.fr", "Re: Fuite toiture",
                    "Le couvreur passe mardi.\n\nLe 03/02/2025, Thomas a écrit :\n> Bonjour", "Wed, 05 Feb 2025 09:00:00 +0100",
                    "<a2@ex>", reponse_a="<a1@ex>", pdf=True))
    boite.add(_mail("Martine <m0@ex.fr>", "t@ex.fr", "RE: Fuite toiture", "On valide le devis du couvreur ?",
                    "Thu, 06 Feb 2025 09:00:00 +0100", "<a3@ex>"))
    boite.add(_mail("Promo <promo@shop.fr>", "t@ex.fr", "Soldes", "-50 % sur tout", "Fri, 07 Feb 2025 09:00:00 +0100",
                    "<a4@ex>"))
    boite.flush()
    return str(chemin)


def _reponse(donnees):
    return SimpleNamespace(model="claude-opus-5-5", stop_reason="end_turn",
                           content=[SimpleNamespace(type="text", text=json.dumps(donnees))],
                           usage=SimpleNamespace(input_tokens=1000, output_tokens=200))


def test_lecture_mbox(membres, mbox):
    imp = Import.objects.create(source="export.mbox")
    services.lire_mbox(imp.pk, mbox)
    imp.refresh_from_db()
    convs = list(imp.conversations.order_by("debut"))
    assert imp.nb_mails == 4 and len(convs) == 2
    toit = convs[0]
    assert toit.nb_mails == 3 and toit.avec_syndic
    assert "Le couvreur passe mardi." in toit.texte and "> Bonjour" not in toit.texte  # citations retirées
    assert PieceImportee.objects.get().conversation == toit
    assert imp.estimation_eur > 0


def test_import_complet_sans_aucun_envoi_puis_publication(client, membres, mbox):
    imp = Import.objects.create(source="export.mbox")
    services.lire_mbox(imp.pk, mbox)
    toit, promo = imp.conversations.order_by("debut")
    tri = {"conversations": [{"id": toit.pk, "hors_sujet": False, "dossier": "Toiture"},
                             {"id": promo.pk, "hors_sujet": True, "dossier": ""}]}
    synthese = {
        "synthese": "En février 2025, une fuite est signalée dans le hall. Le syndic envoie un couvreur.",
        "decisions": [{"date": "2025-02-10", "intitule": "Devis du couvreur accepté", "texte": "Le CS valide le devis."}],
        "questions_syndic": [{"date": "2025-02-03", "question": "Quand passe le couvreur ?",
                              "reponses": [{"date": "2025-02-05", "texte": "Mardi."}], "relances": [],
                              "statut": "repondue"}],
        "sujets_en_suspens": [{"titre": "Vérifier l'étanchéité après les travaux", "texte": ""}],
    }
    client.force_login(membres[0])
    mail.outbox.clear()
    with mock.patch("apps.assistant.client._client") as c:
        c.return_value.beta.messages.create.side_effect = [_reponse(tri), _reponse(synthese)]
        client.post(reverse("historique"), {"action": "analyser"})
        appels = c.return_value.beta.messages.create.call_args_list
    assert appels[0].kwargs["model"] == services.MODELE_TRI
    assert "Bonjour, il pleut" in appels[1].kwargs["messages"][0]["content"][0]["text"]
    imp.refresh_from_db()
    assert imp.statut == Import.A_VERIFIER and imp.budget_eur > 0
    promo.refresh_from_db()
    assert promo.ecartee and promo.texte == ""
    lot = Lot.objects.get()
    assert lot.titre == "Toiture" and lot.elements.count() == 3 and lot.pieces.count() == 1
    assert not mail.outbox  # rien n'est envoyé pendant l'analyse
    assert "Toiture" in client.get(reverse("historique")).content.decode()
    assert "Devis du couvreur accepté" in client.get(lot.get_absolute_url()).content.decode()

    # Validation groupée par les membres, puis publication sans notification
    client.post(reverse("historique"), {"action": "soumettre", "lots": [lot.pk]})
    lot.refresh_from_db()
    assert lot.statut == Lot.VALIDATION
    mail.outbox.clear()
    for m in membres:
        votes.voter(lot.validation, m, "accord")
    votes.cloturer(lot.validation)
    lot.refresh_from_db()
    assert lot.statut == Lot.PUBLIE
    d = Dossier.objects.get(titre="Toiture")
    msg = Message.objects.get(discussion__dossier=d)
    assert "reconstituée à partir des archives" in msg.texte and "fuite est signalée" in msg.texte
    h = DecisionHistorique.objects.get()
    assert h.numero == "H-2025-001" and h.dossier == d
    q = Question.objects.get()
    assert q.importee and q.statut == Question.CLOSE and q.echanges.count() == 2
    assert Sujet.objects.get(source="import").titre.startswith("Vérifier")
    assert lot.conversations.first().texte == ""  # les mails ne restent pas
    assert not [e for e in mail.outbox if "Toiture" in e.subject]
    assert "H-2025-001" in client.get(reverse("registre")).content.decode()

    # Ranger le document retrouvé
    p = PieceImportee.objects.get()
    client.post(reverse("historique_pieces"), {"piece": p.pk, "action": "ranger", "titre": "Devis toiture",
                                               "categorie": "devis"})
    doc = Document.objects.get()
    assert doc.importe and doc.titre == "Devis toiture" and doc.dossier == d


def test_budget_de_l_import_respecte(membres, mbox):
    imp = Import.objects.create(source="export.mbox", budget_eur=1)
    services.lire_mbox(imp.pk, mbox)
    from apps.assistant.models import RequeteIA
    RequeteIA.objects.create(fonction="historique_tri", demande="x", modele="m", ponctuel=True, cout_eur=2)
    with mock.patch("apps.assistant.client._client") as c:
        services.analyser(imp.pk)
        assert not c.return_value.beta.messages.create.called
    imp.refresh_from_db()
    assert "budget" in imp.erreur


def test_seul_un_admin_lance_l_analyse(client, membres, mbox):
    imp = Import.objects.create(source="export.mbox")
    services.lire_mbox(imp.pk, mbox)
    client.force_login(membres[1])
    client.post(reverse("historique"), {"action": "analyser"})
    imp.refresh_from_db()
    assert imp.statut == Import.PREPARE
