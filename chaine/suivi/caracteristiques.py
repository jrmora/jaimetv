"""Caractéristiques des requêtes de « Pick film with AI » pour le suivi de la dérive (étape 6, ⑦).

Les mêmes colonnes sont calculées pour la référence (requêtes du jeu d'évaluation, analysées
avec le code actuel) et pour la production (journal pick_log, filtres tels que compris au
moment de la requête). Le texte des requêtes n'est jamais repris : le rapport publié ne
contient que ces caractéristiques.
"""

import json
import re
from pathlib import Path

from prompt_filters import KINDS, parse_prompt
from recommender import looks_like_title

NUMERIQUES = ("longueur", "mots", "genres", "themes", "plateformes")
CATEGORIELLES = ("mode", "intention", "types", "periode", "duree", "non_vu", "enfants")
TYPES = {("movies",): "films", ("series",): "séries", tuple(sorted(KINDS)): "films et séries"}


def filtres_comme_journal(filtres):
    """Filtres d'une requête analysée, sous la forme enregistrée par /pick dans pick_log (app.py)."""
    return {
        "kinds": list(filtres.kinds), "genres": filtres.genres, "excluded_genres": filtres.excluded_genres,
        "themes": filtres.themes, "providers": filtres.providers, "unknown_providers": filtres.unknown_providers,
        "year_min": filtres.year_min, "year_max": filtres.year_max, "runtime_min": filtres.runtime_min,
        "runtime_max": filtres.runtime_max, "reference": filtres.reference, "unseen": filtres.unseen,
        "kids": filtres.kids, "setting": filtres.setting, "free_text": filtres.free_text,
    }


def caracteristiques(requete, mode, filtres):
    """Une ligne du tableau d'Evidently. `filtres` : dictionnaire du journal, None pour une recherche classique."""
    filtres = filtres or {}
    ia = mode == "ai"
    if not ia:
        intention = "recherche par titre"
    elif filtres.get("reference"):
        intention = "parecido a"
    elif filtres.get("free_text"):
        intention = "description libre"
    else:
        intention = "filtres seulement"

    def oui_non(valeur):
        return "oui" if valeur else "non"

    return {
        "longueur": len(requete),
        "mots": len(re.findall(r"\w+", requete)),
        "mode": "IA" if ia else "recherche",
        "intention": intention,
        "types": TYPES.get(tuple(sorted(filtres.get("kinds") or ())), "—") if ia else "—",
        "genres": len(filtres.get("genres") or ()) + len(filtres.get("excluded_genres") or ()),
        "themes": len(filtres.get("themes") or ()),
        "plateformes": len(filtres.get("providers") or ()) + len(filtres.get("unknown_providers") or ()),
        "periode": oui_non(filtres.get("year_min") is not None or filtres.get("year_max") is not None),
        "duree": oui_non(filtres.get("runtime_min") is not None or filtres.get("runtime_max") is not None),
        "non_vu": oui_non(filtres.get("unseen")),
        "enfants": oui_non(filtres.get("kids")),
    }


def reference(chemin_requetes, plateformes):
    """Caractéristiques des requêtes du jeu d'évaluation, aiguillées comme dans /pick (IA ou recherche)."""
    donnees = json.loads(Path(chemin_requetes).read_text(encoding="utf-8"))
    lignes = []
    for requete in [entree["requete"] for entree in donnees["semantiques"] + donnees["structurees"]]:
        filtres = parse_prompt(requete, plateformes)
        mode = "search" if looks_like_title(requete, filtres) else "ai"
        lignes.append(caracteristiques(requete, mode, filtres_comme_journal(filtres) if mode == "ai" else None))
    return lignes


def production(export):
    """Caractéristiques des requêtes de production (première page seulement : les pages suivantes
    répètent la même requête)."""
    return [caracteristiques(entree["prompt"], entree["mode"], entree["filters"])
            for entree in export["journal"] if entree["page"] == 1]
