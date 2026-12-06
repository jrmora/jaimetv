# ② GitHub — gestionnaire de code source

> Cours : cahier04 (cours 03 et 04). Étape de la chaîne : 1. Statut : terminé.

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

Les règles de protection ne sont pas dans le dépôt : elles se configurent dans GitHub
(*Settings* → *Rules* → *Rulesets*).

| Règle (ensemble « Protection de main », cible : branche par défaut) | Effet |
|---|---|
| *Restrict deletions* | `main` ne peut pas être supprimée |
| *Block force pushes* | L'historique de `main` ne peut pas être réécrit |
| *Require a pull request before merging* (0 approbation) | Tout changement passe par une PR ; 0 approbation car le développeur est seul |
| *Require status checks to pass* : `Tests Python 3.14`, `Tests Python 3.15`, `Tests JavaScript` | La fusion est bloquée tant que l'intégration continue n'est pas au vert |

Branches de travail : `chaine/etape-<n>-<sujet>` pour la chaîne, une branche par
changement pour l'application.

## Comment l'exécuter

```bash
git switch -c chaine/etape-1-integration
# … modifications, commits …
git push -u origin chaine/etape-1-integration
```

Puis ouvrir la *pull request* vers `main` sur GitHub, attendre les trois vérifications et
fusionner.

## Comment vérifier

- Règles actives sur `main`, lisibles sans authentification (dépôt public) :
  `curl https://api.github.com/repos/jrmora/jaimetv/rules/branches/main` renvoie
  `deletion`, `non_fast_forward`, `pull_request` (0 approbation) et
  `required_status_checks` (`Tests Python 3.14`, `Tests Python 3.15`, `Tests JavaScript`).
- Conséquence de ces règles : un *push* direct sur `main` est refusé ; tout changement
  passe par une PR, comme celle qui a clos l'étape 1.
- Dans une PR dont un test échoue, le bouton de fusion reste bloqué.
- Première PR de la chaîne : [#1](https://github.com/jrmora/jaimetv/pull/1), fusionnée
  après les trois vérifications au vert.

## Difficultés rencontrées et solutions

- **Jeton expiré** : le *push* de la première branche de la chaîne a été refusé
  (« Invalid username or token »). Nouveau jeton à portée fine, limité au dépôt, avec les
  permissions *Contents* et *Workflows* en lecture et écriture, enregistré dans le
  trousseau macOS.

## Lien avec le cours

Le cahier04 crée un dépôt avec GitHub Desktop et pousse directement sur `main`.
PickFilm ajoute le flux par branches et *pull requests* et la protection de `main`.
