#!/usr/bin/env bash
# Lance DVC sur le poste avec les identifiants S3 du stockage objet Oracle lus dans le
# trousseau macOS : aucun secret n'est écrit dans le dépôt ni dans .dvc/config.local.
# Usage : chaine/dvc/dvc.sh push | pull | status -c | …
# Clés attendues (security add-generic-password -a pickfilm -s <service> -w) :
#   oci-s3-access-key, oci-s3-secret. Dans GitHub Actions, les mêmes valeurs viennent des
#   secrets du dépôt (variables AWS_ACCESS_KEY_ID et AWS_SECRET_ACCESS_KEY).
set -euo pipefail

DVC=${DVC:-$HOME/.venvs/jaimetv-dvc/bin/dvc}
lire() { security find-generic-password -a pickfilm -s "$1" -w; }

AWS_ACCESS_KEY_ID=$(lire oci-s3-access-key)
AWS_SECRET_ACCESS_KEY=$(lire oci-s3-secret)
# Le stockage objet Oracle refuse les sommes de contrôle « flexibles » que boto3 ajoute
# par défaut depuis 2025 : on ne les envoie que lorsque l'API l'exige.
export AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY \
       AWS_REQUEST_CHECKSUM_CALCULATION=when_required AWS_RESPONSE_CHECKSUM_VALIDATION=when_required

exec "$DVC" "$@"
