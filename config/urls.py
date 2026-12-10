from django.conf import settings
from django.contrib import admin
from django.contrib.auth.decorators import login_not_required
from django.shortcuts import redirect
from django.urls import path
from django.views.static import serve

from apps.accounts import views as comptes
from apps.contrats import views as contrats
from apps.devis import views as devis
from apps.historique import views as historique
from apps.lettre import views as lettre
from apps.notifications import views as notifs
from apps.passerelle import views as passerelle
from apps.reunions import views as reunions
from apps.suivi import views as suivi
from apps.syndic import views as syndic
from apps.discussions import views as disc
from apps.residence import views as res
from apps.votes import views as votes

admin.site.site_header = "Administration"
admin.site.login = login_not_required(lambda request, **kw: redirect("connexion"))

urlpatterns = [
    path("", res.accueil, name="accueil"),
    path("manifest.webmanifest", res.manifest, name="manifest"),
    path("sw.js", res.service_worker, name="sw"),
    path("hors-ligne/", res.hors_ligne, name="hors_ligne"),
    # Connexion
    path("connexion/", comptes.connexion, name="connexion"),
    path("connexion/lien/<str:jeton>/", comptes.lien_magique, name="lien_magique"),
    path("deconnexion/", comptes.deconnexion, name="deconnexion"),
    path("bienvenue/", comptes.bienvenue, name="bienvenue"),
    path("reglages/", comptes.reglages, name="reglages"),
    path("membres/", comptes.membres, name="membres"),
    path("menu/", comptes.menu, name="menu"),
    path("aide/", comptes.aide, name="aide"),
    # Discussions
    path("discussions/", disc.liste, name="discussions"),
    path("discussions/nouvelle/", disc.nouvelle, name="nouvelle_discussion"),
    path("discussions/<int:pk>/", disc.detail, name="discussion"),
    path("discussions/<int:pk>/modifier/", disc.modifier_discussion, name="modifier_discussion"),
    path("dossiers/", disc.dossiers, name="dossiers"),
    path("messages/<int:pk>/modifier/", disc.modifier_message, name="modifier_message"),
    path("messages/<int:pk>/retirer/", disc.retirer_message, name="retirer_message"),
    path("messages/<int:pk>/reaction/<str:type_>/", disc.reagir, name="reagir"),
    path("pieces/<int:pk>/", disc.piece, name="piece"),
    # Votes et décisions
    path("discussions/<int:discussion_pk>/proposer/", votes.proposer, name="proposer"),
    path("avis/", votes.a_voter, name="a_voter"),
    path("avis/<int:pk>/", votes.proposition, name="proposition"),
    path("avis/<int:pk>/modifier/", votes.amender, name="amender"),
    path("avis/<int:pk>/urgence/", votes.urgence, name="urgence"),
    path("v/<str:jeton>/", votes.vote_email, name="vote_email"),
    path("decisions/", votes.registre, name="registre"),
    path("decisions/<str:numero>/", votes.decision, name="decision"),
    # Devis, documents, assistant (lot 2)
    path("devis/", devis.liste, name="liste_devis"),
    path("devis/ajouter/", devis.ajouter, name="ajouter_devis"),
    path("devis/<int:pk>/", devis.fiche, name="devis"),
    path("devis/<int:pk>/fichier/", devis.fichier, name="fichier_devis"),
    path("devis/comparer/<int:dossier_pk>/", devis.comparer, name="comparer_devis"),
    path("devis/vote/<int:dossier_pk>/", devis.soumettre_au_vote, name="soumettre_devis"),
    path("prestataires/", devis.prestataires, name="prestataires"),
    path("prestataires/<int:pk>/", devis.prestataire, name="prestataire"),
    path("documents/", devis.documents, name="documents"),
    path("documents/ajouter/", devis.ajouter_document, name="ajouter_document"),
    path("documents/<int:pk>/", devis.fichier, {"modele": "document"}, name="fichier_document"),
    path("assistant/", devis.journal_ia, name="journal_ia"),
    path("assistant/basculer/", devis.basculer_assistant, name="basculer_assistant"),
    path("assistant/tache/<str:code>/", devis.tache_assistant, name="tache_assistant"),
    path("assistant/<int:discussion_pk>/<str:fonction>/", devis.demander, name="demander_assistant"),
    # Syndic, mails, lettre (lot 3)
    path("syndic/", syndic.accueil, name="syndic"),
    path("syndic/nouvelle/", syndic.nouvelle, name="nouvelle_question"),
    path("syndic/<int:pk>/", syndic.question, name="question"),
    path("syndic/valider/", syndic.valider, name="valider_questions"),
    path("syndic/envoyer/", syndic.envoyer, name="envoyer_syndic"),
    path("syndic/envois/", syndic.bordereaux, name="bordereaux"),
    path("mails-a-trier/", passerelle.a_trier, name="a_trier"),
    path("lettres/", lettre.lettres, name="lettres"),
    path("lettres/<int:pk>/", lettre.lettre, name="lettre"),
    path("lettres/<int:pk>/imprimer/", lettre.imprimer, name="imprimer_lettre"),
    path("lettres/adresses/", lettre.coproprietaires, name="coproprietaires"),
    path("lettre/desinscription/<str:jeton>/", lettre.desinscription, name="desinscription"),
    # Suivi et réunions (lot 4)
    path("suivi/", suivi.suivi, name="suivi"),
    path("dossiers/<int:pk>/", suivi.dossier, name="dossier"),
    path("sujets/<int:pk>/", suivi.sujet, name="sujet"),
    path("messages/<int:pk>/a-traiter/", suivi.a_traiter, name="a_traiter_message"),
    path("signaler/", suivi.signaler, name="signaler"),
    path("sujets/<int:pk>/photo/", suivi.photo_sujet, name="photo_sujet"),
    path("actions/", suivi.actions, name="actions"),
    path("echeancier/", suivi.echeancier, name="echeancier"),
    path("calendrier/<str:jeton>.ics", suivi.calendrier, name="calendrier"),
    path("assemblee-generale/", suivi.dossiers_ag, name="dossiers_ag"),
    path("reunions/", reunions.reunions, name="reunions"),
    path("reunions/<int:pk>/", reunions.reunion, name="reunion"),
    path("reunions/<int:pk>/en-cours/", reunions.seance, name="seance"),
    path("reunions/<int:pk>/compte-rendu/", reunions.compte_rendu, name="compte_rendu"),
    # Lot 5 : contrats, notifications, AG, tableau de bord du syndic
    path("syndic/tableau/", suivi.tableau_syndic, name="tableau_syndic"),
    path("contrats/", contrats.contrats, name="contrats"),
    path("contrats/ajouter/", contrats.modifier, name="ajouter_contrat"),
    path("contrats/<int:pk>/", contrats.contrat, name="contrat"),
    path("contrats/<int:pk>/modifier/", contrats.modifier, name="modifier_contrat"),
    path("notifications/abonner/", notifs.abonner, name="push_abonner"),
    path("notifications/desabonner/", notifs.desabonner, name="push_desabonner"),
    path("notifications/<int:pk>/", notifs.ouverte, name="notification_ouverte"),
    # Import de l'historique
    path("historique/", historique.accueil, name="historique"),
    path("historique/dossier/<int:pk>/", historique.lot, name="historique_lot"),
    path("historique/documents/", historique.pieces, name="historique_pieces"),
    path("historique/documents/<int:pk>/", historique.fichier_piece, name="historique_fichier"),
    path("admin/", admin.site.urls),
]

if settings.DEBUG:
    urlpatterns.append(path("fichiers/<path:path>", serve, {"document_root": settings.MEDIA_ROOT}))
