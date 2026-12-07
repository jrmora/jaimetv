"""Recherche par mots-clés (BM25) sur les titres, synopsis et mots-clés TMDB.

Deux usages : source indépendante du modèle pour constituer les candidats à annoter (on évite
ainsi un jeu d'évaluation qui ne récompenserait que le modèle actuel), et modèle de référence
simple (*baseline*) auquel comparer le modèle sémantique.
"""

import math
import re
from collections import Counter

import numpy as np

from prompt_filters import fold

MOTS_VIDES = set("""
a al algo ante con contra de del desde donde el ella ellas ellos en entre era es esa ese eso esta este
esto estos fue ha hay la las le les lo los mas me mi muy no nos o para pelicula peliculas pero por que
quien se ser serie series si sin sobre su sus tambien te tiene tu un una uno unos y ya haga hacer
""".split())


def mots(texte):
    return [mot for mot in re.findall(r"\w+", fold(texte)[0]) if len(mot) > 2 and mot not in MOTS_VIDES]


class RechercheMotsCles:
    def __init__(self, titres, k1=1.5, b=0.75):
        self.documents = [Counter(mots(" ".join([*titre["titles"], titre["text"], *titre["keywords"]])))
                          for titre in titres]
        self.longueurs = np.array([sum(document.values()) for document in self.documents], dtype=float)
        self.longueur_moyenne = float(self.longueurs.mean()) if len(self.documents) else 0.0
        frequences = Counter(mot for document in self.documents for mot in document)
        total = len(self.documents)
        self.idf = {mot: math.log(1 + (total - nombre + 0.5) / (nombre + 0.5)) for mot, nombre in frequences.items()}
        self.k1, self.b = k1, b

    def scores(self, requete):
        """Score BM25 de chaque titre ; requete est un texte ou une liste de mots."""
        termes = mots(requete) if isinstance(requete, str) else list(requete)
        resultat = np.zeros(len(self.documents), dtype=float)
        for terme in set(termes):
            idf = self.idf.get(terme)
            if idf is None:
                continue
            for position, document in enumerate(self.documents):
                frequence = document.get(terme)
                if frequence:
                    normalisation = 1 - self.b + self.b * self.longueurs[position] / self.longueur_moyenne
                    resultat[position] += idf * frequence * (self.k1 + 1) / (frequence + self.k1 * normalisation)
        return resultat

    def mots_caracteristiques(self, position, nombre=25):
        """Mots les plus distinctifs d'un titre (fréquence × idf), pour chercher des titres semblables."""
        document = self.documents[position]
        return [mot for mot, _ in sorted(document.items(), key=lambda item: -item[1] * self.idf[item[0]])[:nombre]]
