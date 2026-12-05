# ⑦ Evidently — suivi de la dérive en production

> Cours : présentation « Surveillance de modèles en production » (cours 11). Étapes de la
> chaîne : 2 (journalisation) et 6. Statut : à faire.

## Rôle dans la chaîne

Evidently compare les données de production à des données de référence et produit un
rapport de dérive (*data drift*), de valeurs manquantes et de valeurs aberrantes.

## Pourquoi dans PickFilm

Le modèle a été réglé sur un catalogue et sur des requêtes de test. En production :

- le catalogue change à chaque synchronisation (nouveaux titres, genres, plateformes) ;
- les vraies requêtes peuvent différer de celles du jeu d'évaluation (longueur, genres
  demandés, part de requêtes « parecido a », requêtes sans résultat).

Sans *y réel*, on suit aussi un signal indirect : un titre recommandé marqué « vu » ou
ajouté à « Ma liste » après une recherche.

## Entrées → sorties

| Entrées | Sorties |
|---|---|
| Requêtes et résultats journalisés en production (SQLite sur la VM) | Rapport HTML de dérive |
| Référence : requêtes du jeu d'évaluation, extrait du catalogue (DVC) | Publication sur GitHub Pages |
| Catalogue actuel | Alerte si la dérive dépasse un seuil |

## Fichiers

À compléter aux étapes 2 et 6.

## Comment l'exécuter

À compléter à l'étape 6.

## Comment vérifier

À compléter à l'étape 6.

## Difficultés rencontrées et solutions

À compléter.

## Lien avec le cours

La présentation du cours génère un rapport `DataDriftPreset` entre des données
d'entraînement et de production. PickFilm l'exécute dans un workflow planifié de
GitHub Actions plutôt que dans le conteneur de production, pour ne pas consommer la
mémoire de la VM (voir [decisions.md](decisions.md)).
