# PickFilm — Présentation de la chaîne CI/CD

**Cours :** 420-A61-BB — Préparation de la solution d'IA pour la mise en production  
**Travail :** présentation de mi-session — chaîne CI/CD du projet de synthèse  
**Équipe :** Jaime Mora et Paul Cadroas  
**Groupe :** aucun numéro de groupe communiqué  
**Date de présentation :** 15 janvier 2027  
**Durée :** 15 minutes, démonstration comprise  
**Dépôt :** https://github.com/jrmora/jaimetv

> Les résultats ci-dessous correspondent aux éléments consultés le 16 décembre
> 2026. Vérifier les liens et les chiffres avant la présentation : le rapport de
> suivi change chaque jour avec les nouvelles requêtes.

## Diapositive 1 — Page de garde

**Temps : 30 secondes**

### À afficher

- **PickFilm : une chaîne CI/CD pour un recommandeur de films**
- Présentation de mi-session — 420-A61-BB
- Jaime Mora et Paul Cadroas
- 15 janvier 2027
- Équipe sans numéro de groupe communiqué

### Notes orales

Bonjour. Nous allons présenter la chaîne CI/CD de PickFilm, notre application
de recommandation de films et de séries. Nous expliquerons le besoin, les
composantes, leur mise en place, les difficultés rencontrées et un exemple
d'utilisation de la chaîne.

## Diapositive 2 — Pourquoi une chaîne CI/CD ?

**Temps : 1 minute**

### À afficher

- PickFilm classe des films et séries à partir d'une demande en langage naturel.
- Un changement peut casser l'application **ou dégrader les recommandations**.
- Avant : tests et déploiement liés à une mise à jour sur la VM.
- Objectif : tester avant de livrer, mesurer la qualité et suivre la production.

### Notes orales

PickFilm combine une application web, des données de catalogue et un modèle
sémantique préentraîné. Une modification peut fonctionner techniquement tout en
donnant de moins bonnes recommandations. Notre besoin n'est donc pas seulement
de vérifier que le site démarre : nous devons comparer la qualité du classement
et garder une trace de ce qui a été testé avant le déploiement.

## Diapositive 3 — Vue d'ensemble de la chaîne

**Temps : 1 minute**

### À afficher

**Code → GitHub Actions → tests → évaluation → image Docker → production → suivi**

- **DVC** fournit les données de référence.
- **MLflow** conserve les mesures de l'évaluation.
- **Docker Dev** teste l'image ; **Docker Prod** l'exécute sur Oracle.
- **Evidently** produit un rapport de suivi après la livraison.

### Notes orales

Le code est versionné dans GitHub. Un push déclenche l'intégration continue :
les tests et l'évaluation précèdent la construction de l'image. Une image validée
peut ensuite être déployée après approbation. Le suivi examine les données de
production. DVC et MLflow apportent respectivement la reproductibilité des
données et la traçabilité des évaluations.

## Diapositive 4 — DVC : retrouver les mêmes données

**Temps : 1 minute**

### À afficher

- Git garde le code et de petits fichiers `.dvc` ; le contenu est stocké à part.
- Référence : extrait de catalogue, requêtes et jugements.
- Données récupérées dans le stockage objet Oracle par `dvc pull`.
- Le catalogue privé de production ne va pas dans le dépôt Git.

### Notes orales

Pour comparer deux versions, nous devons les évaluer sur les mêmes données.
DVC associe une version des fichiers d'évaluation au code et permet à
GitHub Actions de les récupérer. L'extrait de référence est basé sur des
métadonnées publiques, alors que le catalogue de production contient aussi des
informations privées. Les vecteurs sont recalculés ou placés en cache : ils ne
sont pas versionnés par DVC.

## Diapositive 5 — GitHub Actions : tests et contrôle

**Temps : 1 minute**

### À afficher

- Un **push** déclenche le workflow d'intégration continue.
- Tests Python et JavaScript, puis évaluation du recommandeur.
- Une barrière de qualité vérifie la référence et bloque en cas de régression.
- Construction et tests de l'image seulement après ces contrôles.

### Notes orales

GitHub Actions exécute les tests dans des environnements temporaires. Après les
tests Python, la chaîne récupère les données DVC et lance l'évaluation du modèle.
Si la barrière de qualité échoue, l'étape échoue et l'image n'est pas construite
par cette exécution. La branche principale est protégée par des vérifications
exigées, ce qui évite de fusionner une version qui ne satisfait pas les contrôles.

## Diapositive 6 — MLflow et qualité des recommandations

**Temps : 1 minute 5 secondes**

### À afficher

- MLflow conserve paramètres, métriques et résultats des évaluations.
- Jeu documenté : **27 requêtes sémantiques** et **16 structurées** (24 et 12 au départ).
- Mesure actuelle : **NDCG@10 = 0,701**, contre **0,573 pour BM25**.
- Barrière : tolérance de 0,02, NDCG@10 supérieur à BM25, moyennes sur les mêmes requêtes.
- Sources : [première évaluation, 7 décembre](https://github.com/jrmora/jaimetv/actions/runs/47914923892) ·
  [évaluation du 15 décembre](https://github.com/jrmora/jaimetv/actions/runs/49602241000).

### Notes orales

Le modèle est préentraîné ; nous n'affirmons pas l'avoir réentraîné. Nous
évaluons le recommandeur, ses règles et ses réglages sur un jeu annoté. Le
NDCG@10 tient compte de la position des titres pertinents dans les dix premiers
résultats. Au départ, le modèle atteignait 0,692 contre 0,630 pour BM25. Le jeu
s'est ensuite enrichi de requêtes réelles plus difficiles ; sur le jeu actuel, le
modèle atteint 0,701 contre 0,573 pour BM25. Les deux valeurs ne se comparent pas
directement : elles portent sur des requêtes différentes. C'est pourquoi la
barrière compare toujours des moyennes sur le même ensemble de requêtes.

## Diapositive 7 — Docker Dev : tester l'image

**Temps : 1 minute 5 secondes**

### À afficher

- Une image contient l'application et le modèle.
- Un conteneur temporaire est lancé dans GitHub Actions.
- Tests de fumée : santé, catalogue, page IA et requêtes.
- Après validation sur `main`, l'image est publiée dans GHCR avec le SHA.

### Notes orales

Le but est de tester l'application dans l'image qui sera publiée, et non
seulement les fichiers sources. La chaîne construit un catalogue d'essai à
partir de données de référence, démarre Docker Dev et exécute les tests de
fumée. Un contrôle important vérifie que le modèle est effectivement utilisé :
l'application peut sinon continuer à répondre en mode de repli.

## Diapositive 8 — Docker Prod : livrer avec contrôle

**Temps : 1 minute**

### À afficher

- La même image identifiée par son SHA est destinée à la VM Oracle.
- Une approbation manuelle précède le déploiement.
- Vérification de santé et mécanisme de retour arrière.
- [Exécution de déploiement réussie le 12 décembre](https://github.com/jrmora/jaimetv/actions/runs/48847680944).

### Notes orales

Après la réussite de la CI sur la branche principale, le déploiement attend une
approbation humaine. La VM récupère l'image correspondant au commit, puis
vérifie la santé de l'application. Un mécanisme de retour arrière est prévu en
cas d'échec. Une exécution de décembre montre que les étapes de déploiement et
de vérification depuis Internet ont réussi ; cela ne prouve pas à lui seul tous
les scénarios possibles de retour arrière.

## Diapositive 9 — Evidently : observer après la livraison

**Temps : 1 minute**

### À afficher

- Comparer les caractéristiques des requêtes récentes à la référence.
- Rapport et indicateurs agrégés publiés sur GitHub Pages.
- Alerte de dérive seulement à partir de **10 requêtes**.
- Rapport du 16 décembre : **14 requêtes**, 42 % des colonnes en dérive, **pas de dérive** (seuil 50 %).
- Fait révélé : latence médiane **5,1 s** en production, contre quelques dizaines de ms dans les tests.

### Notes orales

Après la livraison, les demandes des utilisateurs peuvent évoluer. Le workflow
de suivi extrait des données de façon contrôlée et produit un rapport Evidently.
Le 16 décembre, le rapport comptait quatorze requêtes : 42 % des
caractéristiques avaient dérivé (longueur, nombre de mots, genres, intention,
période), sous notre seuil de 50 %. Les vraies requêtes sont plus longues et plus
détaillées que celles du jeu d'évaluation. Quatorze requêtes restent un petit
échantillon. Le suivi a surtout montré ce que les tests ne voient pas : la VM
répond en plusieurs secondes. Le texte brut des requêtes n'est pas publié. Le rapport est une aide à la surveillance, pas une
mesure directe de la satisfaction des utilisateurs.

## Diapositive 10 — Difficultés et solutions

**Temps : 1 minute 5 secondes**

### À afficher

| Difficulté | Solution |
|---|---|
| VM limitée à 1 Gio | Mesurer Docker ; garder un seul conteneur et un secours |
| Service DVC initial indisponible | Utiliser le stockage objet Oracle |
| Réponse possible sans modèle IA | Tester explicitement l'utilisation du modèle |
| Requêtes de production privées | Publier des indicateurs agrégés, pas le texte brut |
| Erreurs vues seulement en production | En faire des cas d'évaluation versionnés (DVC), corriger, mesurer |
| Barrière pénalisant une requête plus difficile | Comparer les moyennes sur les mêmes requêtes |

### Notes orales

La mémoire disponible a influencé plusieurs choix : un seul conteneur et une
préproduction éphémère dans le runner. DagsHub n'acceptait plus d'inscriptions,
donc nous avons utilisé le stockage objet Oracle. Nous avons aussi découvert
qu'un test HTTP seul ne suffisait pas : le site répond même sans modèle.
Les rapports publics ne doivent pas exposer les requêtes brutes. Enfin, en
production, trois demandes réelles étaient mal comprises : « documentales para
ver con niños » proposait « My Child the Killer », une requête sur la ségrégation
renvoyait des westerns, et « ni películas bélicas » renvoyait… des films de
guerre. Chaque cas est devenu une requête du jeu d'évaluation annotée, puis une
correction mesurée par la barrière avant le déploiement. Lors du troisième cas,
la barrière a refusé la PR : la nouvelle requête, plus difficile, faisait baisser
la moyenne. Nous avons corrigé la barrière pour comparer les mêmes requêtes.

## Diapositive 11 — Démonstration : suivre une version

**Temps : 3 minutes**

### À afficher

1. Une exécution CI : tests → évaluation → Docker Dev.
2. Le déploiement correspondant : VM et vérification de santé.
3. Le rapport Evidently : résultats et limite de l'échantillon.

### Notes orales

Nous allons suivre un exemple déjà exécuté, sans lancer un nouveau déploiement.
Dans l'exécution CI, nous montrons les tests, l'évaluation et l'image. Ensuite,
nous ouvrons le déploiement associé à la même version. Enfin, nous consultons
le rapport de suivi et expliquons ce qu'il permet — ou ne permet pas encore —
de conclure. Les étapes détaillées et les liens sont à la fin de ce document.

## Diapositive 12 — Compétences acquises

**Temps : 1 minute 10 secondes**

### À afficher

- Construire un workflow d'intégration et de déploiement.
- Versionner les données et comparer des évaluations.
- Conteneuriser et tester une application avec son modèle.
- Surveiller la production, protéger les données et analyser les limites.
- Choisir une architecture adaptée aux ressources disponibles.

### Notes orales

Ce travail nous a permis de relier les outils étudiés à un besoin concret.
Nous avons appris à distinguer tests fonctionnels et qualité d'un modèle, à
retrouver une version des données, à construire une image reproductible et à
prévoir le suivi après livraison. Nous avons aussi dû justifier nos choix en
fonction des contraintes de mémoire et de confidentialité.

## Diapositive 13 — Conclusion

**Temps : 1 minute 5 secondes**

### À afficher

- Une chaîne pour **tester, mesurer, livrer et surveiller** PickFilm.
- Qualité et traçabilité renforcées ; approbation humaine avant production.
- Limites : jugements d'évaluation et volume de requêtes à enrichir.
- Questions

### Notes orales

La chaîne relie le développement à la production tout en ajoutant une mesure de
la qualité des recommandations. Elle ne remplace ni la revue humaine ni un jeu
d'évaluation représentatif. Nos prochaines améliorations consistent à enrichir
les jugements et à suivre davantage de requêtes, afin de rendre les comparaisons
et la surveillance plus représentatives. Merci. Nous répondons à vos questions.

---

# Démonstration en direct — fiche pratique

**Objectif :** montrer un exemple réel d'utilisation de la chaîne en trois
minutes, en lecture seule. La démonstration est incluse dans les 15 minutes.

## Préparation avant la présentation

1. Ouvrir les liens ci-dessous dans des onglets et vérifier l'accès GitHub.
2. Agrandir le texte et préparer trois captures de secours : CI, déploiement et
   suivi. Ne pas inclure de secrets, de journaux privés ou de requêtes brutes.
3. Vérifier la date et les valeurs du rapport de suivi : elles évoluent.
4. Répéter avec un chronomètre et répartir les prises de parole entre les deux
   membres selon leur préférence.
5. Ne pas appuyer sur **Run workflow**, **Re-run jobs**, **Review deployments**
   ou un bouton de fusion pendant cette démonstration.

## Parcours et texte à dire

| Temps | Écran et chemin | À montrer et à expliquer |
|---|---|---|
| 0:00–1:10 | [CI du 11 décembre](https://github.com/jrmora/jaimetv/actions/runs/48846891065) : GitHub → **Actions → Intégration continue → exécution #20** | Montrer les tâches Python et JavaScript, **Évaluation du modèle**, puis **Image et Docker Dev**. Ouvrir une tâche et montrer ses étapes réussies. « Cette exécution a validé le commit `d596db5` avant la publication de l'image. » |
| 1:10–2:00 | [Déploiement du 12 décembre](https://github.com/jrmora/jaimetv/actions/runs/48847680944) : **Actions → Déploiement en production → exécution #2** | Ouvrir **Déployer en production** ; montrer « Déployer sur la VM Oracle » et « Vérifier la production depuis Internet ». « Il s'agit du même commit `d596db5` ; le déploiement et la vérification ont réussi. » |
| 2:00–3:00 | [Suivi PickFilm](https://jrmora.github.io/jaimetv/) : ouvrir le résumé puis le rapport détaillé si le temps le permet | Montrer le nombre de requêtes, les indicateurs et le statut. « Le rapport compare les caractéristiques à une référence. Sous dix requêtes, nous ne concluons pas sur la dérive. » Au 16 décembre : quatorze requêtes, pas de dérive, latence médiane de 5 s. Lire les valeurs du jour, elles changent. |

La page de l'exécution CI et celle du déploiement indiquent la même révision ;
ne pas présenter le rapport de suivi comme une preuve que la qualité du modèle
est restée stable. Si les journaux exigent une connexion, se connecter avant le
cours avec le compte habituel.

## Plan de secours

- Sans réseau : utiliser les captures préparées des trois écrans et expliquer
  les mêmes étapes ; préciser qu'il s'agit de captures d'exécutions antérieures.
- Sans accès MLflow : le résultat de l'évaluation figure dans l'exécution CI et
  dans le [rapport CML associé à la PR](https://github.com/jrmora/jaimetv/pull/6#issuecomment-7495774104).
  Ne pas prétendre avoir ouvert l'interface MLflow.
- Sans rapport de suivi accessible : montrer la capture et rappeler la date du
  résultat ; ne pas inventer un état actuel.

# Questions possibles

**Pourquoi utiliser DVC si Git existe ?**  
Git versionne le code et les fichiers de suivi `.dvc` ; les données
d'évaluation sont stockées séparément et récupérées dans la bonne version.

**Quelle différence entre tests et barrière de qualité ?**  
Les tests vérifient des comportements attendus ; la barrière compare des
métriques du recommandeur à une référence et peut refuser une régression.

**Le modèle a-t-il été entraîné par l'équipe ?**  
Il est préentraîné. La chaîne évalue notamment les règles et réglages du
recommandeur ; elle ne prouve pas un entraînement effectué par l'équipe.

**Que signifie un workflow vert ?**  
Les étapes exécutées ont réussi selon leurs critères ; cela ne garantit pas
l'absence de tous les défauts ni une qualité parfaite en production.

**Pourquoi une approbation avant production ?**  
Pour conserver une décision humaine avant une action qui touche les vrais
utilisateurs et leurs données.

**Quatorze requêtes suffisent-elles pour conclure sur la dérive ?**  
C'est le minimum de notre règle (au moins dix), pas une preuve solide. Le
résultat dépend de la représentativité des données, et le seuil de 50 % des
colonnes reste un choix.

**Avez-vous corrigé le modèle quand une recommandation était mauvaise ?**  
Non : dans nos trois cas, le modèle n'était pas en cause, c'est la compréhension
de la demande qui l'était (« para niños », « ségrégation », « ni »). Nous avons
ajouté des règles vérifiables, puis mesuré leur effet sur le jeu d'évaluation
avant de déployer (PR #10, #11 et #12).

**Pourquoi la latence est-elle si élevée en production ?**  
La VM gratuite a une très petite part de processeur. Nous l'avons mesuré grâce au
suivi ; la cause exacte n'est pas encore analysée.

# Sources et vérifications

- [Vue d'ensemble et documentation de la chaîne](chaine-cicd/README.md).
- [DVC et données de référence](chaine-cicd/01-dvc.md).
- [GitHub Actions](chaine-cicd/03-github-actions.md).
- [MLflow, mesures et barrière](chaine-cicd/04-mlflow.md).
- [Docker Dev](chaine-cicd/05-docker-dev.md).
- [Docker Prod](chaine-cicd/06-docker-prod.md).
- [Evidently](chaine-cicd/07-evidently.md).
- [Exécution CI du 11 décembre](https://github.com/jrmora/jaimetv/actions/runs/48846891065),
  [déploiement du 12 décembre](https://github.com/jrmora/jaimetv/actions/runs/48847680944)
  et [suivi du 16 décembre](https://github.com/jrmora/jaimetv/actions/runs/49723373272).
- [PR #12 bloquée par la barrière puis acceptée](https://github.com/jrmora/jaimetv/pull/12),
  [rapport CML](https://github.com/jrmora/jaimetv/pull/12#issuecomment-7744091158) et
  [PR #13, correction de la barrière](https://github.com/jrmora/jaimetv/pull/13).
- Cas de production : [PR #10](https://github.com/jrmora/jaimetv/pull/10) (« para niños »),
  [PR #11](https://github.com/jrmora/jaimetv/pull/11) (racisme),
  [PR #12](https://github.com/jrmora/jaimetv/pull/12) (« ni », faits réels, époque).

Cette présentation n'affirme pas que tous les cas de défaillance ont été vérifiés
en production : le retour arrière a été essayé sur le poste, pas sur la VM.
