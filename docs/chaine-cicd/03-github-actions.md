# ③ GitHub Actions — intégration continue et build

> Cours : cahier04 (cours 04). Étapes de la chaîne : 1, 3, 4, 5 et 6. Statut : étapes 1, 3 et 4 terminées, étapes 5 et 6 en cours.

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
| Secrets GitHub (stockage objet Oracle, VM) | Image Docker publiée dans GHCR (*build*) |
| | Résumé de l'exécution et rapport CML dans la PR |

## Fichiers

| Fichier | Rôle |
|---|---|
| [`.github/workflows/integration-continue.yml`](../../.github/workflows/integration-continue.yml) | Workflow d'intégration continue (étapes 1, 3 et 4) |
| [`.github/workflows/deploiement-production.yml`](../../.github/workflows/deploiement-production.yml) | Workflow de déploiement en production (étape 5, voir [06-docker-prod.md](06-docker-prod.md)) |
| [`.github/workflows/suivi-production.yml`](../../.github/workflows/suivi-production.yml) | Workflow planifié de suivi de la production (étape 6, voir [07-evidently.md](07-evidently.md)) |
| [`chaine/ci/resumer_tests.py`](../../chaine/ci/resumer_tests.py) | Ajoute au résumé de l'exécution un tableau des résultats de chaque suite |
| [`updater.py`](../../updater.py) (`DEPLOYMENT_TESTS`) | Liste unique des modules de tests exigés avant un déploiement, utilisée par le workflow et par le déploiement de secours |

Le workflow *Intégration continue* :

| Élément | Valeur | Raison |
|---|---|---|
| Déclencheur | `push` sur toutes les branches, et lancement manuel | Le *push* déclenche la chaîne, comme dans le schéma du cours ; le statut s'affiche aussi dans la PR, car il est attaché au commit |
| Tâche `Tests Python 3.14` | Dépendances complètes, dont ONNX Runtime | Version utilisée par l'IA |
| Tâche `Tests Python 3.15` | Sans ONNX Runtime (pas encore publié pour 3.15) | Vérifie que l'application fonctionne sans IA |
| Tâche `Tests JavaScript` | Node.js 22, `node --test` | Scripts de l'interface |
| `concurrency` | Annule l'exécution précédente de la même branche | Ne pas gaspiller de minutes sur un commit dépassé |
| `permissions: contents: read` | Lecture seule | Principe du moindre privilège |
| Tâche `Évaluation du modèle` | Après les tests Python : `dvc pull`, évaluation, historique MLflow, barrière de qualité, commentaire CML | Voir ci-dessous et [04-mlflow.md](04-mlflow.md) |
| Tâche `Image et Docker Dev` | Après les trois autres : *build*, catalogue d'essai, conteneur éphémère, tests de fumée ; publication dans GHCR sur `main` | Voir [05-docker-dev.md](05-docker-dev.md) ; `packages: write` seulement dans cette tâche |

La tâche *Évaluation du modèle* :

| Étape | Détail |
|---|---|
| Dépendances | `chaine/requirements.txt` (application + MLflow, boto3, DVC) |
| `dvc pull` | Catalogue figé, requêtes et jugements depuis le stockage objet Oracle ; les clés viennent des secrets `OCI_S3_ACCESS_KEY` et `OCI_S3_SECRET` |
| Caches | `actions/cache` garde le modèle (`models/`) et les vecteurs du catalogue (`donnees/cache/`), recalculés seulement si `semantic.py` ou le catalogue changent |
| Historique MLflow | Téléchargé avant l'évaluation, renvoyé après, même si la barrière échoue (la régression reste tracée) |
| Évaluation | `python -m chaine.evaluation.evaluer --barriere` ; code de sortie 1 si la qualité baisse |
| Rapport | Résumé de l'exécution, artefact `evaluation-modele` et commentaire CML dans la PR (pas sur `main`) |
| `permissions` | `pull-requests: write` pour le commentaire, seulement dans cette tâche |
| `concurrency` | Groupe `historique-mlflow` : une évaluation à la fois, sans annulation |

## Comment l'exécuter

Automatiquement à chaque *push*. Manuellement : onglet *Actions* → *Intégration continue*
→ *Run workflow*. En local, les mêmes tests :

```bash
PYTHONPATH=tests python -m unittest $(python -c "from updater import DEPLOYMENT_TESTS; print(' '.join(DEPLOYMENT_TESTS))")
node --test tests/*.js
```

## Comment vérifier

- Onglet *Actions* : chaque exécution affiche trois tâches et un résumé (tableau par suite,
  liste des tests en échec).
- Dans une *pull request* : les trois vérifications apparaissent sous le commit et
  bloquent la fusion si elles échouent (voir [02-github.md](02-github.md)).
- Première exécution (branche de l'étape 1) : trois tâches au vert en moins d'une minute
  ([exécution 47702007294](https://github.com/jrmora/jaimetv/actions/runs/47702007294)).

## Difficultés rencontrées et solutions

- **Liste de tests en double** : le déploiement de secours avait sa propre liste de
  modules dans `updater.py`. Elle est devenue la constante `DEPLOYMENT_TESTS`, lue aussi
  par le workflow : les deux exigent exactement les mêmes tests.
- **Verdict non reconnu** : Python 3.14 colore « OK » avec des codes ANSI même quand la
  sortie est redirigée ; le script de résumé les retire avant l'analyse.
- **Panne de GitHub Actions** : la première exécution de l'étape 3 s'est arrêtée au
  démarrage (`startup_failure`, « An unexpected error has occurred ») pendant une panne
  majeure d'Actions (githubstatus.com). Le workflow n'était pas en cause : la même version,
  poussée de nouveau après la panne, a réussi.
- **Vérification exigée** : la tâche *Évaluation du modèle* a été ajoutée aux
  vérifications exigées de la règle « Protection de main » après sa première exécution
  (GitHub ne propose qu'un nom de vérification déjà vu).
- **Jeton GitHub** : pousser un fichier dans `.github/workflows/` exige la permission
  *Workflows* du jeton, en plus de *Contents*.

## Lien avec le cours

Le cahier04 utilise CML et pousse les fichiers de rapport sur `main` depuis le workflow.
PickFilm publie le rapport CML en commentaire de la PR et dans le résumé de l'exécution,
sans commit depuis le workflow, et utilise des versions à jour des actions.
