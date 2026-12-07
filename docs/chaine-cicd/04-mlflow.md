# ④ MLflow — métriques et modèle

> Cours : cahier01 MLflow (cours 07). Étape de la chaîne : 3. Statut : terminée.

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

## Ce qui est mesuré

| Mesure | Définition | Pourquoi |
|---|---|---|
| NDCG@10 | Gain cumulé actualisé des 10 premiers titres, pertinence binaire, normalisé par le classement idéal | Métrique principale : récompense les titres pertinents placés en tête |
| Précision@10 | Part des 10 premiers titres jugés pertinents | Ce que l'utilisateur voit sur la première page |
| MRR | Moyenne de 1 / rang du premier titre pertinent | L'utilisateur trouve-t-il vite une bonne suggestion ? |
| Rappel@20 | Part des titres pertinents retrouvés dans les 20 premiers | Suivi seulement (pas de seuil) |
| Couverture jugée@10 | Part des 10 premiers titres présentés à l'expert | Un titre non jugé compte comme non pertinent : si la couverture baisse, il faut compléter les jugements |
| Compréhension | Part des 12 requêtes structurées dont les filtres déduits (type, genres, années, durée, plateformes…) sont exactement ceux attendus | Le recommandeur ne vaut rien s'il comprend mal la demande |
| Respect des filtres | Part des résultats des requêtes structurées qui respectent leurs filtres | Aucune suggestion hors des critères demandés |
| Latence (moyenne, p95), mémoire maximale, durée du calcul des vecteurs | Mesurées pendant l'évaluation | Contrainte de la VM de 1 Gio |

Les 24 requêtes sémantiques sont aussi classées par BM25, une recherche par mots-clés
sur les mêmes titres et avec les mêmes filtres : c'est la référence minimale (*baseline*)
que le modèle doit dépasser.

## Fichiers

| Fichier | Rôle |
|---|---|
| [`chaine/evaluation/evaluer.py`](../../chaine/evaluation/evaluer.py) | Évaluation, rapport Markdown, journalisation MLflow et barrière de qualité |
| [`chaine/evaluation/metriques.py`](../../chaine/evaluation/metriques.py) | Métriques de recherche d'information |
| [`chaine/evaluation/reference.json`](../../chaine/evaluation/reference.json) | Référence : valeurs de la dernière version acceptée et tolérance |
| [`chaine/mlflow/historique.py`](../../chaine/mlflow/historique.py) | Télécharge et renvoie l'historique (`mlflow.db`) dans le stockage objet Oracle |
| [`chaine/mlflow/interface.sh`](../../chaine/mlflow/interface.sh) | Lance l'interface MLflow sur le poste avec l'historique de la chaîne |
| [`chaine/requirements.txt`](../../chaine/requirements.txt) | Dépendances de la chaîne (MLflow, boto3, DVC) en plus de l'application |

Dans MLflow, l'expérience `pickfilm-recommandeur` reçoit une exécution par évaluation,
nommée `branche@commit` :

- **paramètres** : modèle, révision, fichier ONNX et son empreinte, architecture, nombre de
  titres et de requêtes, k ;
- **métriques** : celles du tableau ci-dessus, celles de BM25 (`bm25_*`) et le NDCG@10 par
  catégorie de requête (`ndcg_10_description`, `ndcg_10_parecido`, `ndcg_10_theme`) ;
- **étiquettes** : branche, commit, événement GitHub, résultat de la barrière ;
- **artefacts** (dans `s3://pickfilm-chaine/mlflow/artefacts`) : `rapport.md`,
  `resultats.json` (classement et métriques de chaque requête) et `modele.json`
  (identité du modèle évalué).

## Barrière de qualité

Chaque métrique de `reference.json` doit rester au-dessus de sa valeur de référence moins
la tolérance (0,02), et le NDCG@10 du modèle doit dépasser celui de BM25. Sinon la tâche
*Évaluation du modèle* échoue et, comme c'est une vérification exigée par la règle de
protection, la PR ne peut pas être fusionnée.

La référence est une décision, pas un calcul automatique : quand une amélioration est
acceptée, on met à jour `reference.json` dans la même PR, ce qui laisse une trace dans
l'historique Git. Les valeurs viennent toujours d'une exécution de GitHub Actions (x86),
jamais du poste (ARM) : le modèle quantifié n'est pas le même fichier sur les deux
architectures et les résultats diffèrent légèrement.

## Comment l'exécuter

Automatiquement : tâche *Évaluation du modèle* du workflow *Intégration continue*, après
les tests Python (voir [03-github-actions.md](03-github-actions.md)).

Sur le poste (données récupérées avec `chaine/dvc/dvc.sh pull`) :

```bash
pip install -r chaine/requirements.txt
PYTHONPATH=. python -m chaine.evaluation.evaluer --sans-mlflow            # rapport seulement
PYTHONPATH=. python -m chaine.evaluation.evaluer                          # + MLflow local (donnees/mlflow/)
PYTHONPATH=. python -m chaine.evaluation.evaluer --barriere --rapport rapport.md
chaine/mlflow/interface.sh                                                # historique de la chaîne → http://127.0.0.1:5050
```

## Comment vérifier

- Résumé de l'exécution GitHub Actions et commentaire CML dans la PR : tableau des
  métriques, écart avec la référence, contrôles de la barrière, requêtes les plus faibles.
- Interface MLflow (`chaine/mlflow/interface.sh`) : comparer les exécutions de
  l'expérience `pickfilm-recommandeur`, ouvrir les artefacts d'une exécution.
- Première mesure dans GitHub Actions (x86, 8 963 titres), devenue la référence :
  NDCG@10 0,692 contre 0,630 pour BM25, précision@10 0,617, MRR 0,875, compréhension 1,000,
  respect des filtres 1,000, latence moyenne 41 ms (p95 93 ms), mémoire maximale 479 Mio
  ([exécution 47914923892](https://github.com/jrmora/jaimetv/actions/runs/47914923892),
  [commentaire CML](https://github.com/jrmora/jaimetv/pull/6#issuecomment-7495774104)).
  Sur le poste (ARM), NDCG@10 0,709 : l'écart vient du fichier de modèle quantifié propre à
  chaque processeur.
- Durée de la tâche : 7 minutes à la première exécution (installation, modèle, vecteurs),
  moins ensuite grâce aux caches.

## Difficultés rencontrées et solutions

- **Pas de serveur MLflow permanent** : la VM n'a pas la mémoire nécessaire et DagsHub
  n'accepte plus d'inscriptions (voir [decisions.md](decisions.md), D3). L'historique est
  une base SQLite conservée dans le stockage objet : chaque évaluation la télécharge, y
  ajoute son exécution et la renvoie. Pour éviter que deux évaluations simultanées
  s'écrasent, la tâche appartient au groupe de concurrence `historique-mlflow` (une seule
  à la fois, sans annulation).
- **Stockage objet Oracle et boto3** : Oracle refuse les sommes de contrôle « flexibles »
  que boto3 ajoute par défaut ; elles ne sont envoyées que lorsque l'API l'exige
  (`AWS_REQUEST_CHECKSUM_CALCULATION=when_required`, idem pour la réponse).
- **Latence faussée** : la première requête chargeait le modèle ONNX (p95 plus petit que la
  moyenne). Une requête d'échauffement est exclue des mesures.
- **Résultats différents selon le processeur** : voir *Barrière de qualité*.
- **Biais des jugements** : les titres présentés à l'expert venaient du modèle de
  l'époque. Un titre jamais jugé compte comme non pertinent, et la couverture jugée est
  suivie pour savoir quand compléter les jugements.

## Lien avec le cours

Le cahier01 lance un serveur MLflow local et journalise un modèle de régression.
PickFilm conserve l'historique MLflow dans le stockage objet Oracle (accessible depuis
GitHub Actions), consulté avec l'interface MLflow lancée sur le poste, et ajoute une barrière de qualité comme dans l'exemple vu en classe (« le modèle ne passe
en production que si la métrique dépasse le seuil »).
