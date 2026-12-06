# ① DVC — versionnement des données et du modèle

> Cours : cahier05 (cours 06). Étape de la chaîne : 2. Statut : à faire.

## Rôle dans la chaîne

Git versionne le code, mais pas les fichiers volumineux ou privés dont dépend
l'évaluation du modèle. DVC les versionne à côté du code : Git ne contient que de petits
fichiers `.dvc` (empreinte et taille), et le contenu est stocké dans un dépôt distant
(*remote*). Chaque commit désigne ainsi une version précise des données.

## Pourquoi dans PickFilm

- Le catalogue réel (`catalog.db`) contient des données privées (accès IPTV) et ne doit
  jamais aller dans Git.
- L'évaluation doit toujours porter sur les mêmes données pour que deux exécutions
  soient comparables.
- GitHub Actions doit pouvoir récupérer ces données sans accès à la VM.

## Entrées → sorties

| Entrées (versionnées avec DVC) | Sorties |
|---|---|
| Jeu d'évaluation : requêtes et titres attendus, validé par un expert du domaine | `dvc pull` dans GitHub Actions et sur le poste |
| Extrait anonymisé du catalogue (titres, synopsis, genres, plateformes, votes) | Référence pour l'évaluation (④) et pour la dérive (⑦) |
| Index des plongements de l'extrait | Évaluation sans recalculer les vecteurs |
| Modèle ONNX et tokeniseur | Même modèle évalué et déployé |

## Fichiers

À compléter à l'étape 2.

## Comment l'exécuter

À compléter à l'étape 2.

## Comment vérifier

À compléter à l'étape 2.

## Difficultés rencontrées et solutions

À compléter à l'étape 2.

## Lien avec le cours

Le cahier05 utilise Google Drive comme *remote*. PickFilm utilise DagsHub, qui offre au
même endroit un *remote* DVC et un serveur MLflow accessibles depuis GitHub Actions
(voir [decisions.md](decisions.md)).
