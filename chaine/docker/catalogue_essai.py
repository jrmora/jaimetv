"""Construit le catalogue d'essai de Docker Dev (étape 4 de la chaîne).

À partir du catalogue figé versionné avec DVC (données publiques de TMDB, sans données IPTV),
écrit une base SQLite de PickFilm avec les titres les plus votés, puis les indexe pour l'IA
avec le modèle de l'image. Lancé dans l'image elle-même, avant les tests de fumée :

  docker run --rm -v "$PWD/donnees/reference:/reference:ro" -v "$DOSSIER:/donnees" \\
      --entrypoint python <image> -m chaine.docker.catalogue_essai

Le code de sortie est 1 si l'indexation échoue : le modèle de l'image est alors inutilisable.
"""

import argparse
import logging
import sys
import time
from pathlib import Path

from catalog import CatalogStore, fingerprint
from chaine.evaluation.catalogue_fige import charger
from semantic import SemanticEncoder
from semantic_jobs import SemanticIndexer

CATEGORIE = {"category_id": "1", "category_name": "Essai"}
CLES = {"movies": "stream_id", "series": "series_id"}


def charge_utile(titre):
    """Fiche TMDB minimale dont le texte sémantique (titre, genres, synopsis) redonne celui du catalogue figé."""
    nom = titre["titles"][0]
    prefixe = " ".join(partie for partie in (nom, " ".join(titre["genres"])) if partie)
    synopsis = titre["text"][len(prefixe):].strip() if titre["text"].startswith(prefixe) else titre["text"]
    return {
        "status": "matched", "id": titre["tmdb_id"], "title": nom,
        "original_title": titre["titles"][-1], "genres": titre["genres"], "keywords": titre["keywords"],
        "overview": synopsis, "providers": {"flatrate": titre["providers"]},
        "release_date": f"{titre['year']}-01-01" if titre["year"] else None,
        "runtime": titre["runtime"], "votes": titre["votes"], "rating": 7,
    }


def selectionner(titres, films, series):
    """Les plus votés de chaque type, dans un ordre stable."""
    par_type = {"movies": films, "series": series}
    choisis = []
    for kind, nombre in par_type.items():
        candidats = sorted((titre for titre in titres if titre["kind"] == kind and titre["titles"]),
                           key=lambda titre: (-titre["votes"], titre["tmdb_id"]))
        choisis.extend(candidats[:nombre])
    return choisis


def construire(chemin_base, titres):
    store = CatalogStore(chemin_base)
    instantane = {"vod_categories": [CATEGORIE], "series_categories": [CATEGORIE], "movies": [], "series": []}
    for numero, titre in enumerate(titres, start=1):
        instantane[titre["kind"]].append({CLES[titre["kind"]]: numero, "name": titre["titles"][0],
                                          "category_id": CATEGORIE["category_id"]})
    store.replace(instantane)
    for numero, titre in enumerate(titres, start=1):
        brut = store.detail(titre["kind"], str(numero))["data"]
        store.save_tmdb(titre["kind"], str(numero), "CA", fingerprint(brut), charge_utile(titre))
    return store


def indexer(store, journal):
    """Indexation IA avec le vrai travail de l'application (semantic_jobs), comme le bouton de l'administration."""
    indexeur = SemanticIndexer(store, journal, SemanticEncoder())
    if not indexeur.start():
        return {"status": "failed", "error": "indexation non démarrée"}
    while indexeur.status()["status"] == "running":
        time.sleep(0.5)
    return indexeur.status()


def main(arguments=None):
    analyseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analyseur.add_argument("--catalogue", type=Path, default=Path("/reference/catalogue.json.gz"))
    analyseur.add_argument("--base", type=Path, default=Path("/donnees/catalog.db"))
    analyseur.add_argument("--films", type=int, default=300)
    analyseur.add_argument("--series", type=int, default=100)
    options = analyseur.parse_args(arguments)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    journal = logging.getLogger("catalogue_essai")

    titres = selectionner(charger(options.catalogue)["titres"], options.films, options.series)
    debut = time.perf_counter()
    store = construire(options.base, titres)
    etat = indexer(store, journal)
    couverture = store.semantic_coverage(SemanticEncoder().model_id)
    print(f"Catalogue d'essai : {len(titres)} titres, {couverture['indexed']}/{couverture['total']} indexés "
          f"en {time.perf_counter() - debut:.1f} s (état : {etat['status']}) → {options.base}")
    return 0 if etat["status"] == "completed" and couverture["indexed"] == couverture["total"] > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
