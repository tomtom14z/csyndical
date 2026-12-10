#!/bin/sh
# Sauvegarde quotidienne : base de données + fichiers joints, chiffrée, 30 jours gardés.
# À lancer chaque nuit (cron) depuis le dossier de l'installation :
#   0 3 * * * cd /opt/cs && ./scripts/sauvegarde.sh
# La phrase de chiffrement est dans le fichier .sauvegarde-phrase (à garder aussi hors du serveur).
# Copier ensuite le dossier sauvegardes/ hors du serveur (stockage objet, autre machine).
set -eu
DOSSIER=sauvegardes
JOUR=$(date +%Y-%m-%d)
mkdir -p "$DOSSIER"
docker compose exec -T db pg_dump -U cs cs > "$DOSSIER/base-$JOUR.sql"
docker compose run --rm -T --no-deps -v "$PWD/$DOSSIER:/sortie" web tar czf "/sortie/fichiers-$JOUR.tgz" -C /data fichiers
tar czf - -C "$DOSSIER" "base-$JOUR.sql" "fichiers-$JOUR.tgz" | \
  openssl enc -aes-256-cbc -pbkdf2 -salt -pass file:.sauvegarde-phrase -out "$DOSSIER/cs-$JOUR.tgz.enc"
rm "$DOSSIER/base-$JOUR.sql" "$DOSSIER/fichiers-$JOUR.tgz"
find "$DOSSIER" -name 'cs-*.tgz.enc' -mtime +30 -delete
echo "Sauvegarde faite : $DOSSIER/cs-$JOUR.tgz.enc"
