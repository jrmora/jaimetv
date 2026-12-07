"""Synchronise l'historique MLflow (base SQLite) avec le stockage objet Oracle.

Les exécutions de GitHub Actions ne gardent rien d'une fois sur l'autre : chaque évaluation
télécharge mlflow.db, y ajoute son exécution puis la renvoie. Les artefacts (rapport,
résultats) vont directement dans s3://pickfilm-chaine/mlflow/artefacts.

Usage : python -m chaine.mlflow.historique telecharger | televerser [--fichier chemin]
Identifiants : AWS_ACCESS_KEY_ID et AWS_SECRET_ACCESS_KEY (secrets du dépôt ou trousseau).
"""

import argparse
import os
from pathlib import Path

from chaine.evaluation.catalogue_fige import DONNEES

POINT_ACCES = "https://axvhvnrnflqi.compat.objectstorage.ca-montreal-1.oraclecloud.com"
REGION = "ca-montreal-1"
COMPARTIMENT = "pickfilm-chaine"
CLE = "mlflow/mlflow.db"
FICHIER = DONNEES / "mlflow" / "mlflow.db"


def client():
    import boto3
    from botocore.config import Config

    # Le stockage objet Oracle refuse les sommes de contrôle « flexibles » ajoutées par défaut.
    configuration = Config(request_checksum_calculation="when_required", response_checksum_validation="when_required")
    return boto3.client("s3", endpoint_url=os.environ.get("MLFLOW_S3_ENDPOINT_URL", POINT_ACCES),
                        region_name=REGION, config=configuration)


def telecharger(fichier=FICHIER, s3=None):
    """Retourne False si l'historique n'existe pas encore (première exécution)."""
    from botocore.exceptions import ClientError

    s3 = s3 or client()
    fichier.parent.mkdir(parents=True, exist_ok=True)
    try:
        s3.download_file(COMPARTIMENT, CLE, str(fichier))
    except ClientError as erreur:
        if erreur.response.get("Error", {}).get("Code") in ("404", "NoSuchKey"):
            return False
        raise
    return True


def televerser(fichier=FICHIER, s3=None):
    (s3 or client()).upload_file(str(fichier), COMPARTIMENT, CLE)


def main(arguments=None):
    analyseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analyseur.add_argument("action", choices=("telecharger", "televerser"))
    analyseur.add_argument("--fichier", type=Path, default=FICHIER)
    options = analyseur.parse_args(arguments)
    if options.action == "telecharger":
        trouve = telecharger(options.fichier)
        print(f"Historique MLflow {'téléchargé' if trouve else 'absent : il sera créé'} ({options.fichier})")
    else:
        televerser(options.fichier)
        print(f"Historique MLflow envoyé vers s3://{COMPARTIMENT}/{CLE}")


if __name__ == "__main__":
    main()
