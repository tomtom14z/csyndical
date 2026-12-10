# Essayer l'appli à la maison

Pour tester l'appli sur un NAS ou un ordinateur de la maison, avant de louer un serveur. Pas besoin de nom de domaine, ni de boîte mail, ni de clé payante.

## 1. Le modèle local sur le Mac mini (gratuit)

1. Installer Ollama depuis ollama.com, puis l'ouvrir.
2. Dans le Terminal, télécharger un modèle de taille moyenne (8 à 14 milliards de paramètres pour 16 Go), qui écrit bien le français. Par exemple : `ollama pull gemma3:12b` (il sait aussi lire les photos et les scans).
3. Si Docker tourne sur une autre machine (le NAS), autoriser Ollama à répondre sur le réseau de la maison : `launchctl setenv OLLAMA_HOST "0.0.0.0:11434"`, puis quitter et rouvrir Ollama. Noter l'adresse du Mac (Réglages Système > Réseau), par exemple 192.168.1.60. Le Mac doit rester allumé pendant les essais.

Si Docker tourne sur le Mac lui-même, l'étape 3 est inutile : l'adresse à mettre plus bas est `http://host.docker.internal:11434`.

## 2. L'appli dans Docker

Sur la machine qui a Docker (NAS avec Docker, ou Docker Desktop sur le Mac) :

```sh
git clone https://github.com/tomtom14z/csyndical.git cs && cd cs
git checkout socle-lot1
cp .env.maison.exemple .env
```

Ouvrir `.env` et remplir : l'adresse de la machine Docker (3 endroits), `SECRET_KEY`, `POSTGRES_PASSWORD` (n'importe quel mot de passe), l'adresse du Mac pour `ASSISTANT_LOCAL_URL`, et le nom du modèle choisi.

Sur un NAS Synology, on peut aussi passer par Container Manager > Projet > Créer, en choisissant le dossier `cs` : il lit `docker-compose.yml` tout seul.

```sh
docker compose up -d --build
docker compose exec web python manage.py installer --nom "CS Amiraux Atlantique" --residence "Les Amiraux Atlantique"
docker compose exec web python manage.py ajouter_membre thomas@exemple.fr Thomas --admin
docker compose exec web python manage.py lien_connexion thomas@exemple.fr
```

La dernière commande affiche un lien (par exemple `http://192.168.1.50:8080/connexion/lien/…`) : l'ouvrir dans le navigateur, depuis le réseau de la maison. Ensuite, ajouter d'autres membres de test par Menu > Administration. Comme il n'y a pas de boîte mail, les mails s'affichent dans `docker compose logs taches`.

## 3. L'assistant : local d'abord, payant seulement avec accord

- Chaque tâche de l'assistant (lire un devis, résumer, lettre, compte rendu…) utilise le modèle local.
- La page Menu > Assistant montre, tâche par tâche, quel modèle est utilisé. Un administrateur peut faire passer **une** tâche au modèle payant ; une page de confirmation indique le coût approximatif. On peut revenir au local à tout moment.
- Si le modèle local ne répond pas (Mac éteint) ou n'y arrive pas, l'appli le dit et ne bascule **jamais** seule vers le payant.
- Limites du modèle local : pas de recherche sur internet, documents très longs coupés, et des réponses moins fines. Les scans et photos ne sont lus que si le modèle sait lire les images (`ASSISTANT_LOCAL_IMAGES=1`).

## Ce qui ne marche pas pendant l'essai

- Notifications sur le téléphone : elles demandent une adresse en HTTPS (donc le vrai serveur).
- Réponses par mail et envoi au syndic : il faut la boîte mail du domaine.
- Installer l'appli sur l'écran d'accueil du téléphone : possible seulement en HTTPS.

## Arrêter, recommencer

`docker compose down` arrête tout (les données restent). `docker compose down -v` efface aussi les données de test.
