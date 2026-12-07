#!/usr/bin/env bash
# Ouvre l'interface MLflow sur le poste avec l'historique de la chaîne : télécharge mlflow.db
# depuis le stockage objet Oracle puis lance le serveur MLflow sur http://127.0.0.1:5050
# (le port 5000 est pris par AirPlay sur macOS). Les artefacts sont lus dans le stockage objet
# par le serveur avec les identifiants du trousseau macOS (voir chaine/dvc/dvc.sh).
# Usage : chaine/mlflow/interface.sh [port]
set -euo pipefail

RACINE=$(cd "$(dirname "$0")/../.." && pwd)
PYTHON=${PYTHON:-$HOME/.venvs/jaimetv-chaine/bin/python}
PORT=${1:-5050}
lire() { security find-generic-password -a pickfilm -s "$1" -w; }

AWS_ACCESS_KEY_ID=$(lire oci-s3-access-key)
AWS_SECRET_ACCESS_KEY=$(lire oci-s3-secret)
export AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY \
       AWS_REQUEST_CHECKSUM_CALCULATION=when_required AWS_RESPONSE_CHECKSUM_VALIDATION=when_required \
       AWS_DEFAULT_REGION=ca-montreal-1 \
       MLFLOW_S3_ENDPOINT_URL=https://axvhvnrnflqi.compat.objectstorage.ca-montreal-1.oraclecloud.com

cd "$RACINE"
PYTHONPATH=. "$PYTHON" -m chaine.mlflow.historique telecharger
exec "$PYTHON" -m mlflow server --backend-store-uri "sqlite:///$RACINE/donnees/mlflow/mlflow.db" \
     --host 127.0.0.1 --port "$PORT"
