# ③ GitHub Actions — intégration continue et build

> Cours : cahier04 (cours 04). Étapes de la chaîne : 1, 3, 4 et 5. Statut : à faire.

## Rôle dans la chaîne

GitHub Actions est le serveur d'intégration continue : à chaque *push* ou *pull request*,
il exécute les workflows du dossier `.github/workflows/` sur des machines éphémères
(*runners*) et orchestre toutes les autres composantes.

## Pourquoi dans PickFilm

Le déploiement « maison » exécutait une partie des tests sur la VM de production, au
moment du déploiement. Avec GitHub Actions, la validation se fait **avant** la fusion,
hors de la production, et le résultat est visible dans la *pull request*.

## Entrées → sorties

| Entrées | Sorties |
|---|---|
| Code de la branche | Résultat des tests (Python 3.14 et 3.15, JavaScript) |
| Données récupérées avec DVC (①) | Exécution MLflow avec métriques (④) |
| Secrets GitHub (DagsHub, Oracle) | Image Docker publiée dans GHCR (*build*) |
| | Résumé de l'exécution et rapport CML dans la PR |

## Fichiers

À compléter aux étapes 1, 3, 4 et 5.

## Comment l'exécuter

À compléter à l'étape 1.

## Comment vérifier

À compléter à l'étape 1.

## Difficultés rencontrées et solutions

À compléter au fil des étapes.

## Lien avec le cours

Le cahier04 utilise CML et pousse les fichiers de rapport sur `main` depuis le workflow.
PickFilm publie le rapport CML en commentaire de la PR et dans le résumé de l'exécution,
sans commit depuis le workflow, et utilise des versions à jour des actions.
