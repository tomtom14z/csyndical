from django.conf import settings
from django.contrib import admin
from django.contrib.auth.decorators import login_not_required
from django.shortcuts import redirect
from django.urls import path
from django.views.static import serve

from apps.accounts import views as comptes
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
    path("admin/", admin.site.urls),
]

if settings.DEBUG:
    urlpatterns.append(path("fichiers/<path:path>", serve, {"document_root": settings.MEDIA_ROOT}))
