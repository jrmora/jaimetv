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

## Journalisation des requêtes (étape 2)

Chaque requête de *Pick film with AI* ajoute une ligne à la table `pick_log` du catalogue
SQLite de production (méthode `CatalogStore.log_pick`, appelée par la route `/pick` dans
`app.py`). La journalisation commence avant Evidently pour accumuler des données réelles.

| Colonne | Contenu | Usage pour le suivi |
|---|---|---|
| `created_at` | Date UTC | Fenêtres de comparaison (semaine, mois) |
| `prompt` | Texte de la requête | Longueur, vocabulaire |
| `mode` | `ai` ou `search` | Part de requêtes traitées par l'IA |
| `page`, `language` | Page demandée, langue de l'interface | Filtrer les premières pages ; contexte |
| `order_used` | `similar` (IA) ou `votes` | Part de requêtes qui utilisent le modèle |
| `filters` | JSON : types, genres, thèmes, plateformes, années, durée, titre de référence, « no visto », texte libre, nombre d'avertissements | Distribution des caractéristiques demandées |
| `total` | Nombre de résultats | Requêtes sans résultat |
| `results` | JSON : `[type, id, id TMDB, score]` des titres affichés | Scores de similarité ; signal indirect |
| `error` | Message si le modèle était indisponible | Disponibilité |
| `duration_ms` | Temps de traitement | Performance |

Le signal indirect (*y réel* approché) se calcule sans suivre les clics : un titre de
`results` marqué « vu » (`watched_movies`, `watched_series`) ou ajouté à « Ma liste »
(`watchlist`) après `created_at`. Une erreur d'écriture du journal n'empêche jamais
d'afficher la réponse (avertissement dans le journal de l'application).

## Fichiers

À compléter à l'étape 6.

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
