# Appli du conseil syndical

Application web installable (PWA) qui donne au conseil syndical un espace pour discuter, voter et garder la trace de ses décisions. Pensée d'abord pour des personnes âgées : gros boutons, grands textes, mots simples, et tout est faisable par email.

Le cahier des charges et les maquettes validées font référence. Cette version contient les **lots 1 à 5** et l'**import de l'historique** (fait une fois, avant la mise en service).

## Ce que fait le lot 1

- **Connexion sans mot de passe** : lien reçu par email (valable 20 minutes, une seule fois), ou code à 6 chiffres. On reste connecté un an sur l'appareil.
- **Première connexion guidée** : taille du texte, puis « Comment voulez-vous être prévenu ? » et « À quelle fréquence ? ».
- **Deux affichages** au choix dans « Mes réglages » : simplifié (par défaut) ou complet.
- **Membres et rôles** : président, porte-parole, administrateurs techniques. Les rôles sont des tâches, pas des pouvoirs de décision.
- **Dossiers et discussions** en bulles (ses messages à droite en bleu, les autres à gauche avec leur nom, séparés par jour), lu / non lu, recherche, citation, mention @Prénom, réactions « Vu » et « Merci », message modifié avec historique visible, message retiré avec confirmation.
- **Pièces jointes** (PDF, photos, documents, 20 Mo maximum) et **vidéos YouTube** lisibles dans la discussion.
- **Votes** : « Adoptée si personne ne s'y oppose » (consentement), pour ou contre, choix entre plusieurs possibilités, simple sondage. Règles du cahier : 5 jours par défaut, au moins 2 jours, quorum à la majorité des membres, opposition obligatoirement expliquée, nouvelle version qui remet les réponses à zéro, deux tours d'opposition puis vote pour ou contre, urgence déclarée par deux membres (48 h), réponses masquées jusqu'à la fin, vote secret justifié, changement de réponse historisé, clôture et relances automatiques.
- **Registre des décisions** numérotées (D-2026-001…), jamais modifiées, filtres par année et dossier, export tableur.
- **Emails** : nouveau message, vote ouvert avec gros boutons de vote (une page de confirmation s'ouvre, sans mot de passe), rappels 2 jours puis 1 jour avant la fin, résultat.
- **Journal** des actions sensibles, visible des administrateurs.

## Lot 2 : devis et assistant

- Fiches de devis et de factures, comparatif côte à côte, « Soumettre au vote » prérempli, alertes de seuils votés en AG, facture comparée au devis accepté.
- Bibliothèque de documents (versions), annuaire des prestataires.
- Assistant : modèle local gratuit (Ollama) essayé d'abord ; une tâche ne passe au modèle payant (API d'Anthropic) qu'après accord d'un administrateur. Fonctions : analyse de devis, comparatif, résumé de fil, repérage de questions, réponses citant les documents. Signé « Assistant », journal des demandes et de leur coût, plafond mensuel avec alerte à 80 %.

## Lot 3 : email et syndic

- Répondre à un mail de l'appli ajoute la réponse dans la bonne discussion ; un mail nouveau ouvre une discussion ; résumé quotidien.
- Questions au syndic : panier, accord des membres en 72 h, envoi numéroté par le porte-parole, réponses du syndic rangées toutes seules, relances proposées après 15 jours.
- Lettre aux copropriétaires préparée par l'assistant, corrigée et validée par les membres, envoyée par email et imprimable pour le hall.

## Lot 4 : suivi et réunions

- « À trier » (signalements avec photo, messages « À traiter »), étapes de chaque dossier avec choses à cocher, actions avec rappels, dates à venir et agenda du téléphone (.ics).
- Réunions : ordre du jour validé puis envoyé au syndic (ses points seulement), mode réunion avec minuteur, prise de notes, compte rendu préparé, validé puis envoyé. Enregistrement seulement si tous sont d'accord, effacé après validation. La transcription automatique attend le choix du service (réglage `TRANSCRIPTION_SERVICE`).

## Lot 5 : confort et pilotage

- Notifications sur le téléphone ou l'ordinateur (Web Push, gratuit), heures calmes, email de rattrapage si la notification n'est pas ouverte en 2 h (« les deux »), email de secours si le téléphone ne répond plus. Clés à créer une fois : `python manage.py cles_notifications`.
- Contrats récurrents : date limite pour résilier, alertes 3 mois puis 1 mois avant, reconduction, évolution des prix.
- « Le syndic répond-il ? » : délais, retards, relances, année par année.
- Préparer l'AG : bilan de la période imprimable en PDF, tableau des décisions, rapport du conseil préparé par l'assistant.
- Export complet (données + fichiers) : `python manage.py exporter`.

## Import de l'historique

- Export .mbox de la messagerie (et documents d'un dossier) ; les mails sont regroupés en conversations, citations et signatures retirées.
- L'assistant écarte les mails hors sujet (petit modèle, peu coûteux), range le reste par dossier, puis rédige pour chaque dossier une synthèse neutre, les décisions retrouvées, les échanges avec le syndic et les sujets en suspens.
- Coût estimé avant de lancer, budget séparé et plafonné. Tout reste « à vérifier » jusqu'à l'accord des membres (72 h, plusieurs dossiers à la fois). Publication sans aucun envoi : synthèse dans le dossier, décisions H-2025-001 « reconstituées à partir des archives », questions historiques, sujets dans « À trier ». Les mails eux-mêmes ne sont jamais publiés.

## Essayer à la maison

Voir [docs/essai-a-la-maison.md](docs/essai-a-la-maison.md) : Docker sur un NAS ou un Mac, modèle local gratuit (Ollama), sans domaine ni boîte mail.

## Essayer sur un ordinateur (développement)

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
export DEBUG=1 DATABASE_URL=postgres://cs:cs@localhost:5432/cs
python manage.py migrate
python manage.py demo            # données fictives
python manage.py runserver
```

Ouvrir http://localhost:8000, se connecter avec `martine@exemple.fr` : le lien et le code s'affichent dans la console.

Tests : `python -m pytest`

## Mettre en ligne

Voir [docs/installation.md](docs/installation.md).
