# Installation et exploitation

Une installation par résidence : même code, données séparées, sa propre adresse (par exemple `amiraux.app2doc.fr`).

## Ce qu'il faut

- Un petit serveur Linux en France ou dans l'UE (2 Go de mémoire suffisent), avec Docker.
- Une entrée DNS `amiraux.app2doc.fr` qui pointe vers le serveur.
- Une boîte email sur le domaine, avec ses réglages SMTP, et les enregistrements SPF, DKIM et DMARC pour éviter le spam.

## Première mise en route

```sh
git clone https://github.com/tomtom14z/csyndical.git /opt/cs && cd /opt/cs
cp .env.exemple .env      # puis remplir les valeurs
docker compose up -d --build
docker compose exec web python manage.py installer --nom "CS Amiraux Atlantique" --residence "Les Amiraux Atlantique" \
    --email-interne cs@amiraux.app2doc.fr --email-public syndic@amiraux.app2doc.fr
docker compose exec web python manage.py ajouter_membre thomas@exemple.fr Thomas --admin
```

Caddy obtient le certificat HTTPS tout seul. Se connecter ensuite avec son adresse : le lien arrive par email.

Les autres membres s'ajoutent dans **Menu > Administration > Membres**. Désigner **au moins deux administrateurs techniques** (cahier des charges), pour ne pas dépendre d'une seule personne.

## Mettre à jour

```sh
cd /opt/cs && git pull && docker compose up -d --build
```

Les changements de base de données s'appliquent au démarrage.

## Sauvegardes

1. Créer une phrase de chiffrement : `openssl rand -base64 32 > .sauvegarde-phrase`, et en garder une copie hors du serveur.
2. Programmer `scripts/sauvegarde.sh` chaque nuit (voir l'en-tête du script). Il garde 30 jours.
3. Copier le dossier `sauvegardes/` hors du serveur, et tester une restauration de temps en temps.

Restaurer : déchiffrer avec `openssl enc -d -aes-256-cbc -pbkdf2 -pass file:.sauvegarde-phrase -in cs-AAAA-MM-JJ.tgz.enc | tar xz`, puis recharger `base-….sql` avec `psql` et remettre `fichiers-….tgz` dans le volume `fichiers`.

## Tâches automatiques

Le service `taches` clôture les votes à l'échéance (toutes les 5 minutes), envoie les rappels, relève les mails, envoie les notifications retardées par les heures calmes, prévient avant les échéances des contrats et des actions. Elles sont créées (ou complétées après une mise à jour) par la commande `installer`, qu'on peut relancer sans risque.

## Notifications sur le téléphone

Une seule fois : `docker compose exec web python manage.py cles_notifications`, recopier les deux lignes dans `.env` (avec `VAPID_CONTACT=` une adresse de contact), puis `docker compose up -d`. Chaque membre active ensuite les notifications dans « Mes réglages ». Sur iPhone, l'appli doit d'abord être ajoutée à l'écran d'accueil (la page l'explique).

## Export complet

`docker compose exec web python manage.py exporter /app/fichiers/export.zip` : toutes les données et tous les fichiers dans une archive, à garder hors du serveur.

## Import de l'historique (une fois, avant la mise en service)

1. Sur le Mac, dans Mail : ranger dans une boîte les seuls messages du conseil syndical, puis menu Boîte aux lettres > « Exporter la boîte aux lettres… ». On obtient un dossier contenant un fichier `mbox`.
2. Dans l'appli : Menu > Historique à vérifier > « Importer un export de messagerie » (administrateur), ou en ligne de commande : `docker compose cp export.mbox web:/tmp/ && docker compose exec web python manage.py importer_historique /tmp/export.mbox --documents /tmp/documents`. Le fichier reçu par la page est effacé dès qu'il est lu.
3. La page affiche le coût estimé de l'analyse. Un administrateur la lance avec un budget à ne pas dépasser (séparé du budget mensuel).
4. Les membres relisent chaque dossier (synthèse, décisions retrouvées, échanges avec le syndic), puis donnent leur accord en 72 h. Rien n'est envoyé à personne pendant l'import ; le texte des mails est effacé une fois le dossier publié ou écarté.
5. Les documents retrouvés se rangent ensuite dans la bibliothèque (« Ranger les documents retrouvés »).
