"""Métriques de recherche d'information pour l'évaluation du recommandeur.

Pertinence binaire : un titre est pertinent s'il figure parmi les titres choisis par
l'expert (jugements.json). Un titre non jugé compte comme non pertinent (choix prudent :
une nouvelle version qui propose des titres jamais vus par l'expert n'est pas avantagée).
"""

import math


def precision(classement, pertinents, k):
    return sum(titre in pertinents for titre in classement[:k]) / k


def rappel(classement, pertinents, k):
    return sum(titre in pertinents for titre in classement[:k]) / len(pertinents) if pertinents else 0.0


def ndcg(classement, pertinents, k):
    """NDCG@k binaire : récompense les titres pertinents placés en tête."""
    gain = sum(1 / math.log2(rang + 2) for rang, titre in enumerate(classement[:k]) if titre in pertinents)
    ideal = sum(1 / math.log2(rang + 2) for rang in range(min(len(pertinents), k)))
    return gain / ideal if ideal else 0.0


def rang_reciproque(classement, pertinents):
    """1 / rang du premier titre pertinent (0 s'il n'y en a aucun) ; la moyenne donne le MRR."""
    return next((1 / (rang + 1) for rang, titre in enumerate(classement) if titre in pertinents), 0.0)


def couverture_jugee(classement, juges, k):
    """Part des k premiers titres qui ont été présentés à l'expert : si elle baisse, les
    métriques sous-estiment la qualité et le jeu d'évaluation doit être complété."""
    return sum(titre in juges for titre in classement[:k]) / k if classement else 0.0


def centile(valeurs, p):
    valeurs = sorted(valeurs)
    if not valeurs:
        return 0.0
    position = (len(valeurs) - 1) * p / 100
    bas, haut = math.floor(position), math.ceil(position)
    return valeurs[bas] + (valeurs[haut] - valeurs[bas]) * (position - bas)
