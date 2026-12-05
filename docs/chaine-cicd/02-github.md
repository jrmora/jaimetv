# ② GitHub — gestionnaire de code source

> Cours : cahier04 (cours 03 et 04). Étape de la chaîne : 1. Statut : à faire.

## Rôle dans la chaîne

GitHub héberge le dépôt `jrmora/jaimetv` et constitue le point d'entrée de la chaîne :
chaque *push* déclenche GitHub Actions (③), et chaque *pull request* affiche le résultat
de la chaîne avant la fusion.

## Pourquoi dans PickFilm

Jusqu'ici, les changements étaient poussés directement sur `main`. Avec la chaîne :

- chaque changement passe par une branche et une *pull request* ;
- `main` est protégée : la fusion est impossible tant que la chaîne n'est pas au vert ;
- l'historique relie chaque version déployée à son commit, à son image Docker et à son
  exécution MLflow.

## Entrées → sorties

| Entrées | Sorties |
|---|---|
| Commits du développeur sur une branche | Déclenchement de GitHub Actions |
| Fichiers `.dvc` (pointeurs vers les données) | Statut de la PR, rapport CML en commentaire |
| | Branche `main` qui ne contient que des versions validées |

## Fichiers

À compléter à l'étape 1 (règles de protection de `main`, modèle de PR).

## Comment l'exécuter

À compléter à l'étape 1.

## Comment vérifier

À compléter à l'étape 1.

## Difficultés rencontrées et solutions

À compléter à l'étape 1.

## Lien avec le cours

Le cahier04 crée un dépôt avec GitHub Desktop et pousse directement sur `main`.
PickFilm ajoute le flux par branches et *pull requests* et la protection de `main`.
