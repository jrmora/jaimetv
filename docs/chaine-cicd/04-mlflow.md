# ④ MLflow — métriques et modèle

> Cours : cahier01 MLflow (cours 07). Étape de la chaîne : 3. Statut : à faire.

## Rôle dans la chaîne

MLflow conserve l'historique de chaque évaluation : paramètres (modèle, quantification,
poids du recommandeur), métriques et artefacts. Il permet de comparer une version à la
précédente et de décider si elle peut passer en production.

## Pourquoi dans PickFilm

Le modèle sémantique n'est pas réentraîné : il est préentraîné. Ce qui évolue, ce sont
les poids du recommandeur (genres, popularité, mots-clés), les règles de filtrage et,
éventuellement, la variante du modèle. Jusqu'ici, ces choix étaient faits « à l'œil »,
sans mesure.

Il n'existe pas de valeur réelle (*y réel*) pour une recommandation : c'est le cas 3 vu
en classe. Elle est donc définie par un expert du domaine, dans un jeu d'évaluation
validé (①).

## Entrées → sorties

| Entrées | Sorties |
|---|---|
| Jeu d'évaluation et extrait du catalogue (DVC) | Paramètres : modèle, révision, quantification, poids |
| Code du recommandeur de la branche | Métriques : précision@k, NDCG@k, latence par requête, mémoire |
| Référence (*baseline*) : dernière version acceptée | Artefacts : résultats détaillés par requête, modèle |
| | Décision de la barrière de qualité (réussite ou échec) |

## Fichiers

À compléter à l'étape 3.

## Comment l'exécuter

À compléter à l'étape 3.

## Comment vérifier

À compléter à l'étape 3.

## Difficultés rencontrées et solutions

À compléter à l'étape 3.

## Lien avec le cours

Le cahier01 lance un serveur MLflow local et journalise un modèle de régression.
PickFilm conserve l'historique MLflow dans le stockage objet Oracle (accessible depuis
GitHub Actions), consulté avec l'interface MLflow lancée dans Docker, et ajoute une barrière de qualité comme dans l'exemple vu en classe (« le modèle ne passe
en production que si la métrique dépasse le seuil »).
