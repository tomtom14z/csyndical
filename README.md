# Appli du conseil syndical

Application web installable (PWA) qui donne au conseil syndical un espace pour discuter, voter et garder la trace de ses décisions. Pensée d'abord pour des personnes âgées : gros boutons, grands textes, mots simples, et tout est faisable par email.

Le cahier des charges et les maquettes validées font référence. Cette version correspond au **lot 1 (le socle)**.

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

Prévu dans les lots suivants : questions au syndic et réponses par mail (lot 3), devis et assistant IA (lot 2), réunions (lot 4), notifications sur le téléphone (lot 5).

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
