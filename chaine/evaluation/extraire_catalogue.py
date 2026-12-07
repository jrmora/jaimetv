"""Extrait le catalogue de référence de l'évaluation à partir d'une base SQLite de PickFilm.

Usage : python -m chaine.evaluation.extraire_catalogue --db catalog.db
Écrit donnees/reference/catalogue.json.gz (versionné avec DVC).
"""

import argparse
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from catalog import CatalogStore
from chaine.evaluation.catalogue_fige import FICHIER_CATALOGUE, enregistrer, extraire


def main(arguments=None):
    analyseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analyseur.add_argument("--db", required=True, type=Path, help="Base SQLite de PickFilm (lue seulement)")
    analyseur.add_argument("--sortie", type=Path, default=FICHIER_CATALOGUE)
    options = analyseur.parse_args(arguments)
    if not options.db.is_file():
        analyseur.error(f"Base introuvable : {options.db}")
    # CatalogStore met le schéma à jour à l'ouverture : on travaille sur une copie.
    with tempfile.TemporaryDirectory() as dossier:
        copie = Path(dossier) / "catalog.db"
        with closing(sqlite3.connect(options.db)) as source, closing(sqlite3.connect(copie)) as cible:
            source.backup(cible)
        extrait = extraire(CatalogStore(copie))
    enregistrer(extrait, options.sortie)
    titres = extrait["titres"]
    films = sum(titre["kind"] == "movies" for titre in titres)
    print(f"{len(titres)} titres ({films} films, {len(titres) - films} séries) → {options.sortie}")
    print(f"Empreinte : {extrait['empreinte']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
