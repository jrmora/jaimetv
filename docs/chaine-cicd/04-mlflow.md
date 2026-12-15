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
| Compréhension | Part des 16 requêtes structurées dont les filtres déduits (type, genres, années, durée, plateformes…) sont exactement ceux attendus | Le recommandeur ne vaut rien s'il comprend mal la demande |
| Respect des filtres | Part des résultats des requêtes structurées qui respectent leurs filtres | Aucune suggestion hors des critères demandés |
| Latence (moyenne, p95), mémoire maximale, durée du calcul des vecteurs | Mesurées pendant l'évaluation | Contrainte de la VM de 1 Gio |

Les 27 requêtes sémantiques sont aussi classées par BM25, une recherche par mots-clés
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

Les moyennes sont comparées **sur les mêmes requêtes** : `reference.json` liste les requêtes
sur lesquelles la référence a été mesurée, et la barrière ne calcule ses moyennes que sur
celles-ci. Les requêtes ajoutées depuis sont évaluées, journalisées dans MLflow et signalées
dans le rapport, mais ne comptent qu'une fois la référence mise à jour avec elles.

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

## Exemple : une erreur vue en production corrige le jeu d'évaluation

Le 14 décembre 2026, en production, « Documentales para ver con niños » proposait « Juicio al
diablo » ou « Evil Lives Here: My Child The Killer ». Cause : « para niños » n'était pas compris
comme une contrainte ; ces mots servaient au tri par ressemblance, et le modèle rapprochait
« niños » de *child*. Il n'y avait rien à réentraîner : TMDB ne donne pas d'âge recommandé.

1. **Correctif** : filtre « Para niños » dans `prompt_filters.py` (genre Familia, Animación ou
   Kids, ou documentaire nature et animaux ; jamais de genre ni de mot-clé adulte).
2. **Jeu d'évaluation** (DVC) : requêtes `t09` et `s13` ajoutées ; candidats réunis aussi
   *sans* le filtre (BM25 sur la requête entière) pour que l'expert voie les titres écartés ;
   21 candidats jugés, 10 pertinents. `t07` (« Películas de navidad para niños ») rejugée :
   12 de ses 13 titres pertinents passent le filtre.
3. **Mesure** (poste, ARM) : `t09` NDCG@10 0,927 ; NDCG@10 global 0,709 → 0,717 ; compréhension
   et respect des filtres 1,000. Dans la PR #10 (x86) : NDCG@10 0,692 → 0,705,
   précision@10 0,617 → 0,624, MRR 0,875 → 0,910 ; la référence est mise à jour avec ces valeurs.
4. **Suivi** (⑦) : le journal enregistre le filtre (`kids`) et Evidently suit la part des
   requêtes « pour enfants ».

Le même soir, « Relacionados con la segregacion racial en estados unidos » proposait des
westerns et de la science-fiction, sans Green Book. Même cause et même boucle : thème
« racismo » (mots-clés TMDB *racism*, *racial segregation*, *civil rights*… ou synopsis),
requêtes `t10` et `s14`, 23 candidats jugés dont 12 pertinents. Sur `t10` (poste) : NDCG@10
0,567 → 0,931, précision@10 0,5 → 0,9 ; les autres requêtes ne bougent pas. Deux essais non
retenus parce que la mesure ne les justifiait pas : un bonus de classement pour les titres
étiquetés par TMDB (aucune métrique ne change) ; et `t10` garde la requête telle qu'elle a été
tapée, sans accents, car les accents changent le classement (Green Book 7ᵉ avec
« segregación… Estados Unidos », 19ᵉ sans) : piste d'amélioration mesurable.

Le 15 décembre, une requête longue (« Películas basadas en hechos reales sobre personas que
lucharon contra injusticias sociales o políticas, ambientadas antes de 1980, que no sean
documentales ni películas bélicas ») renvoyait **uniquement** des films de guerre : « ni
películas bélicas » était compris comme une demande. Corrections : « ni » après une négation
exclut aussi (requête de régression `s16`, « Comedias sin terror ni drama ») ; thème
« hechos reales » (mots-clés TMDB *based on true story*, *biography*) ; « ambientada antes
de 1980 » désigne l'époque de l'histoire (mots-clés TMDB `1960s`, `19th century`) et non la
date de sortie. Résultat : 94 films au lieu de 3. `d09` (7 pertinents sur 21) : NDCG@10 0,42,
contre 0,14 pour BM25. Le classement reste perfectible (des histoires vraies sans lutte
contre l'injustice passent devant) ; la requête sert désormais à mesurer ces progrès.
Le NDCG@10 moyen baisse (0,726 → 0,714) parce qu'une requête difficile s'ajoute ; sans
elle, les 26 autres requêtes donnent exactement la même valeur qu'avant.

C'est la boucle complète de la chaîne : la production révèle un défaut, le défaut devient un
cas d'évaluation versionné, la correction est mesurée avant d'être déployée.

## Difficultés rencontrées et solutions

- **La barrière punissait l'ajout d'une requête difficile** (PR #12, 15 décembre 2026) : la
  nouvelle requête `d09` (premier titre pertinent en 3ᵉ position) faisait passer le MRR moyen
  de 0,913 à 0,892, sous le seuil de 0,893, alors que les 26 requêtes existantes donnaient
  exactement les mêmes valeurs. Mieux tester était traité comme une régression. Solution : la
  barrière compare des moyennes sur l'ensemble de requêtes de la référence (voir *Barrière de
  qualité*). Les deux ajouts précédents étaient passés par chance : les nouvelles requêtes
  étaient faciles et relevaient la moyenne.

- **Annoter quelques requêtes sans perdre les autres** : la page d'annotation réécrivait
  `jugements.json` avec ses seules requêtes. `generer_candidats --requetes t07,t09` produit une
  page partielle (les candidats déjà jugés y restent, avec leurs décisions) et le serveur
  d'annotation fusionne désormais avec les jugements existants.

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
