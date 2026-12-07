"""Catalogue figé pour l'évaluation du recommandeur.

L'extrait ne contient que des données publiques de TMDB (titres, synopsis, genres, mots-clés,
plateformes, année, durée, votes) : aucune donnée IPTV. Les identifiants du fournisseur sont
remplacés par « <type>-<id TMDB> ». CatalogueFige remplace CatalogStore auprès du recommandeur
(semantic_titles, semantic_vectors, watched_record_ids) ; les vecteurs sont recalculés avec
l'encodeur courant, donc avec le modèle de l'image évaluée.
"""

import gzip
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

RACINE = Path(__file__).resolve().parents[2]
DONNEES = RACINE / "donnees"
FICHIER_CATALOGUE = DONNEES / "reference" / "catalogue.json.gz"
DOSSIER_CACHE = DONNEES / "cache"
CHAMPS = ("kind", "tmdb_id", "text", "overview", "latin", "titles", "genres", "keywords", "providers",
          "year", "runtime", "votes")


def extraire(store):
    """Titres du catalogue tels que les voit le recommandeur, sans données IPTV."""
    titres = []
    for entree in store.semantic_titles().values():
        titre = {champ: entree[champ] for champ in CHAMPS}
        titre["record_ids"] = [f"{entree['kind']}-{entree['tmdb_id']}"]
        titres.append(titre)
    titres.sort(key=lambda titre: (titre["kind"], titre["tmdb_id"]))
    return {"version": 1, "extrait_le": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "empreinte": empreinte(titres), "titres": titres}


def empreinte(titres):
    contenu = json.dumps(titres, ensure_ascii=False, sort_keys=True).encode()
    return hashlib.sha256(contenu).hexdigest()


def enregistrer(extrait, chemin=FICHIER_CATALOGUE):
    chemin.parent.mkdir(parents=True, exist_ok=True)
    contenu = json.dumps(extrait, ensure_ascii=False, sort_keys=True, indent=1).encode()
    # mtime=0 : même contenu, même fichier compressé (et même empreinte DVC).
    with open(chemin, "wb") as brut, gzip.GzipFile(fileobj=brut, mode="wb", mtime=0) as fichier:
        fichier.write(contenu)


def charger(chemin=FICHIER_CATALOGUE):
    with gzip.open(chemin, "rt", encoding="utf-8") as fichier:
        extrait = json.load(fichier)
    if extrait.get("version") != 1 or empreinte(extrait["titres"]) != extrait["empreinte"]:
        raise ValueError(f"Extrait du catalogue invalide ou modifié : {chemin}")
    return extrait


class CatalogueFige:
    """Remplace CatalogStore auprès du recommandeur, à partir d'un extrait."""

    def __init__(self, titres, vecteurs=None, modele=None):
        self.titres = {(titre["kind"], titre["tmdb_id"]): titre for titre in titres}
        self.vecteurs = vecteurs or {}
        self.modele = modele

    def semantic_titles(self, country="CA"):
        return self.titres

    def semantic_vectors(self, model):
        return self.vecteurs if model == self.modele else {}

    def watched_record_ids(self, kind):
        # Aucun titre vu : l'évaluation ne dépend pas de l'historique de l'utilisateur.
        return set()


def calculer_vecteurs(titres, encodeur, dossier_cache=DOSSIER_CACHE, journal=print):
    """Vecteur de chaque titre, un texte à la fois (comme l'indexation de l'application).
    Le résultat est mis en cache par modèle et par contenu du catalogue."""
    modele = encodeur.model_id
    cle = hashlib.sha256((modele + empreinte(titres)).encode()).hexdigest()[:16]
    cache = dossier_cache / f"vecteurs-{cle}.npy"
    if cache.exists():
        matrice = np.load(cache)
    else:
        matrice = np.zeros((len(titres), 384), dtype=np.float32)
        for position, titre in enumerate(titres):
            matrice[position] = encodeur.encode(titre["text"])
            if (position + 1) % 1000 == 0:
                journal(f"Vecteurs calculés : {position + 1} / {len(titres)}")
        dossier_cache.mkdir(parents=True, exist_ok=True)
        np.save(cache, matrice)
    return {(titre["kind"], titre["tmdb_id"]): matrice[position].tobytes()
            for position, titre in enumerate(titres)}, modele
