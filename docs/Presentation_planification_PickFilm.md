# PickFilm — Présentation de la planification

**Projet pédagogique :** assistant IA de recommandation de films et de séries  
**Équipe :** Paul et Jaime  
**Outil de planification :** Azure DevOps Boards  
**Document de référence :** [Cahier des charges PickFilm](Cahier_des_charges_PickFilm%203.docx)

---

## 1. Le projet en bref

PickFilm aide une personne à choisir un film ou une série à partir d'une demande
en langage naturel, par exemple : « Je cherche une série de science-fiction. »

Le moteur recherche et classe des titres déjà présents dans un catalogue local,
à partir des métadonnées disponibles. Il combine une recherche sémantique et des
filtres exacts. L'inférence doit s'effectuer localement, sans envoyer les demandes
à un service d'IA externe.

**Hors périmètre :** génération de critiques ou de scénarios, lecture ou
distribution de vidéos, et garantie de critères que les métadonnées ne permettent
pas de vérifier.

## 2. Pourquoi Azure DevOps ?

Azure DevOps Boards permet de rendre le travail visible et de le suivre :

- regrouper les travaux par grands thèmes ;
- transformer les besoins en *user stories* avec des critères d'acceptation ;
- organiser le backlog par priorité ;
- représenter les responsabilités de l'équipe ;
- planifier les itérations et suivre l'avancement.

Le projet [PickFilm](https://grupomadis.visualstudio.com/PickFilm) a été créé
dans l'organisation **grupomadis**, avec une visibilité privée et le processus
**Agile**. Le [backlog des thèmes](https://grupomadis.visualstudio.com/PickFilm/_backlogs/backlog/PickFilm%20Team/Features)
contient **7 features et 19 user stories**.

> **Accès :** le projet est privé. 

## 3. Organisation de l'équipe

L'équipe réelle comprend deux étudiants : **Paul et Jaime**. Pour illustrer le
fonctionnement d'une équipe multidisciplinaire plus grande, chacun porte
plusieurs casquettes selon le travail à réaliser.

| Étiquette utilisée | Responsabilité représentée |
|---|---|
| `Paul-Developer` | Développement du moteur et traitement des limites |
| `Paul-DataAnalyst` | Comparaison des approches de recommandation |
| `Paul-MLDeveloper` | Optimisation du modèle pour l'inférence locale |
| `Paul-QA` | Préparation et annotation des essais |
| `Paul-ProductOwner` | Documentation et préparation de la livraison |
| `Jaime-Developer` | Développement de la recherche et des filtres |
| `Jaime-DataAnalyst` | Mise en place de la référence TF-IDF |
| `Jaime-ProductOwner` | Validation des critères de réussite |
| `Jaime-FrontendDeveloper` | Intégration de l'interface |

Ces noms sont des **étiquettes de rôle**, et non des comptes supplémentaires.
Des stories et des tâches sont également affectées aux comptes Azure DevOps de
Paul ou de Jaime.

## 4. Structure du backlog

Dans le processus Agile choisi, un grand thème est représenté par une **feature**.
Chaque feature regroupe des **user stories** liées à ce thème. Les six premiers
thèmes suivent les phases du cahier des charges ; le septième présente la chaîne
CI/CD et MLOps.

| Ordre | Feature | Résultat visé |
|---:|---|---|
| 1 | [Corpus local et baseline TF-IDF](https://grupomadis.visualstudio.com/PickFilm/_workitems/edit/141/) | Préparer les données et une référence lexicale |
| 2 | [Recherche sémantique et similarité](https://grupomadis.visualstudio.com/PickFilm/_workitems/edit/146/) | Rechercher par description ou par titre de référence |
| 3 | [Contraintes exactes et limites](https://grupomadis.visualstudio.com/PickFilm/_workitems/edit/145/) | Respecter les filtres et signaler les limites |
| 4 | [Optimisation ONNX et performance](https://grupomadis.visualstudio.com/PickFilm/_workitems/edit/144/) | Exécuter le modèle dans les contraintes de la cible |
| 5 | [Évaluation humaine et validation](https://grupomadis.visualstudio.com/PickFilm/_workitems/edit/143/) | Mesurer la pertinence et vérifier la confidentialité |
| 6 | [Intégration PickFilm et livraison](https://grupomadis.visualstudio.com/PickFilm/_workitems/edit/142/) | Présenter les résultats et documenter la validation |
| 7 | [Chaîne CI/CD et MLOps](https://grupomadis.visualstudio.com/PickFilm/_workitems/edit/183/) | Tester, livrer et surveiller le recommandeur |

## 5. Les 19 user stories

Les éléments ci-dessous résument les critères inscrits dans Azure DevOps. Chaque
titre donne accès à la fiche correspondante.

Chaque story possède une estimation initiale en **story points** (3, 5 ou 8),
à revoir en équipe. Ces points représentent un effort relatif, pas des heures.

### Thème 1 — Corpus local et baseline

1. **[Préparer un corpus local exploitable](https://grupomadis.visualstudio.com/PickFilm/_workitems/edit/147/)** — `Paul-Developer`  
   Préparer une base de recherche reproductible à partir des titres, résumés et
   genres disponibles. La copie SQLite du laboratoire est ouverte en lecture
   seule et les métadonnées manquantes ne sont pas inventées.
2. **[Établir la baseline TF-IDF](https://grupomadis.visualstudio.com/PickFilm/_workitems/edit/148/)** — `Jaime-DataAnalyst`  
   Calculer une référence lexicale avec TF-IDF et similarité cosinus, puis
   conserver les résultats des prompts de fumée pour comparaison.

### Thème 2 — Recherche sémantique

3. **[Recommander à partir d'une demande libre](https://grupomadis.visualstudio.com/PickFilm/_workitems/edit/149/)** — `Paul-Developer`  
   Traiter la demande localement et afficher les titres classés par pages de
   20 au maximum. La vérification systématique des scores finis reste à faire.
4. **[Trouver des titres similaires à une œuvre](https://grupomadis.visualstudio.com/PickFilm/_workitems/edit/150/)** — `Jaime-Developer`  
   Proposer des titres similaires, paginés à 20, en excluant l'œuvre de
   référence et sa saga ; afficher un message si elle est introuvable.
5. **[Comparer MiniLM à la baseline](https://grupomadis.visualstudio.com/PickFilm/_workitems/edit/151/)** — `Paul-DataAnalyst`  
   Comparer les classements de TF-IDF et du modèle multilingue préentraîné
   MiniLM sur les mêmes prompts, sans ajuster les poids du modèle.

### Thème 3 — Contraintes et limites

6. **[Respecter les filtres explicites vérifiables](https://grupomadis.visualstudio.com/PickFilm/_workitems/edit/152/)** — `Jaime-Developer`  
   Appliquer séparément du classement les contraintes reconnues de type, genre,
   période ou plateforme. Tous les résultats doivent respecter ces filtres.
7. **[Signaler les critères non vérifiables](https://grupomadis.visualstudio.com/PickFilm/_workitems/edit/153/)** — `Paul-Developer`  
   Afficher des exemples lorsque l'entrée est vide et signaler les critères non
   pris en charge ou absents des métadonnées, sans promesse non fondée.

### Thème 4 — Optimisation

8. **[Optimiser l'inférence locale avec ONNX INT8](https://grupomadis.visualstudio.com/PickFilm/_workitems/edit/154/)** — `Paul-MLDeveloper`  
   Comparer FP32 et ONNX INT8, vérifier la compatibilité x86_64 et mesurer une
   mémoire RSS inférieure à 850 Mio sur une instance de 1 Gio.
9. **[Mettre en cache l'index et mesurer la latence](https://grupomadis.visualstudio.com/PickFilm/_workitems/edit/155/)** — `Jaime-Developer`  
   Pré-calculer ou mettre en cache l'index pour éviter de réencoder le catalogue
   à chaque requête ; viser moins de 50 ms de latence moyenne après chargement.

### Thème 5 — Évaluation

10. **[Constituer et annoter le jeu d'évaluation](https://grupomadis.visualstudio.com/PickFilm/_workitems/edit/156/)** — `Paul-QA`  
    Constituer le jeu effectif : 25 requêtes sémantiques avec jugements de
    pertinence et 13 requêtes structurées avec filtres attendus.
11. **[Valider la qualité et la confidentialité](https://grupomadis.visualstudio.com/PickFilm/_workitems/edit/157/)** — `Jaime-ProductOwner`  
    Mesurer la qualité avec MLflow et BM25 ; vérifier les échanges réseau et
    documenter les résultats et écarts.

### Thème 6 — Intégration et livraison

12. **[Afficher les recommandations dans PickFilm](https://grupomadis.visualstudio.com/PickFilm/_workitems/edit/158/)** — `Jaime-FrontendDeveloper`  
    Permettre la saisie et afficher les cartes paginées, les types, les filtres
    compris, l'ordre et les avertissements.
13. **[Documenter la validation et la livraison](https://grupomadis.visualstudio.com/PickFilm/_workitems/edit/159/)** — `Paul-ProductOwner`  
    Rassembler le comparatif de modèles, le jeu d'évaluation et un rapport sur la
    qualité, la latence, la mémoire, la compatibilité, la confidentialité, les
    essais et les limites.

### Thème 7 — Chaîne CI/CD et MLOps

14. **[Versionner les données avec DVC](https://grupomadis.visualstudio.com/PickFilm/_workitems/edit/184/)** — **Closed**  
    Rendre les évaluations reproductibles sans publier les données privées.
15. **[Automatiser l'intégration continue](https://grupomadis.visualstudio.com/PickFilm/_workitems/edit/185/)** — **Closed**  
    Exécuter les tests et l'évaluation à chaque changement avec GitHub Actions.
16. **[Suivre les évaluations avec MLflow](https://grupomadis.visualstudio.com/PickFilm/_workitems/edit/186/)** — **Closed**  
    Conserver les métriques et comparer les résultats à une référence.
17. **[Construire et tester l'image Docker](https://grupomadis.visualstudio.com/PickFilm/_workitems/edit/187/)** — **Closed**  
    Vérifier l'image dans un conteneur de développement avant sa publication.
18. **[Déployer en production](https://grupomadis.visualstudio.com/PickFilm/_workitems/edit/188/)** — **Active**  
    Prévoir l'approbation, la vérification de santé et le retour arrière.
19. **[Surveiller la dérive avec Evidently](https://grupomadis.visualstudio.com/PickFilm/_workitems/edit/189/)** — **Active**  
    Comparer les requêtes de production à la référence et signaler une dérive.

Le laboratoire compare **TF-IDF** et MiniLM ; la chaîne CI utilise **BM25**
comme référence lexicale sur le jeu d'évaluation. Ces deux baselines répondent
à des étapes différentes.

Les critères initiaux de cinq résultats et d'une évaluation de 50 candidats ont
été conservés dans les fiches concernées comme objectifs initiaux non validés.
Ils ont été remplacés par des critères correspondant au produit et au protocole
effectifs ; les deux méthodes d'évaluation ne sont pas équivalentes.

## 6. Exemple de user story

**Besoin :** recommander à partir d'une demande libre.

> En tant qu'utilisateur, je veux saisir une demande en langage naturel afin de
> découvrir des titres pertinents du catalogue local.

**Critères d'acceptation :**

- la demande est traitée par le recommandeur local ;
- les titres classés sont présentés par pages de 20 au maximum ;
- les filtres compris et les limites sont signalés.

La fiche complète est accessible dans
[Azure DevOps](https://grupomadis.visualstudio.com/PickFilm/_workitems/edit/149/).

## 7. Indicateurs de réussite du projet

Ces valeurs sont des **objectifs à vérifier**, et non des résultats validés par
la création du backlog.

| Indicateur | Objectif ou vérification |
|---|---|
| Résultats techniques | Pages de 20 titres au maximum ; référence et saga exclues pour une recherche de similarité ; scores finis à vérifier systématiquement |
| Filtres reconnus | 100 % des résultats respectent les contraintes exactes reconnues |
| Pertinence humaine | Protocole initial : 70 % sur 50 résultats, non validé ; protocole actuel : NDCG@10 et précision@10 sur le jeu versionné |
| Latence | Moyenne inférieure à 50 ms par prompt après chargement de l'index |
| Mémoire | RSS maximale inférieure à 850 Mio, modèle quantifié chargé sur une instance de 1 Gio |
| Confidentialité | Inférence locale ; un titre non trouvé localement peut être recherché dans TMDB. Vérification complète du trafic à faire |
| Portabilité | Compatibilité du modèle quantifié vérifiée sur l'architecture x86_64 cible |

## 8. Sprints et prochaines étapes

La répartition a été **reconstituée après coup** à partir des commits et des
exécutions disponibles ; les périodes ne prouvent pas que les fiches existaient
à ces dates. Les dates de fermeture Azure DevOps restent celles des modifications
réelles. La revue du code se base sur le commit `9b66003` ; les modifications
locales non commises ne font pas partie de cette reconstruction.

| Période | Travaux représentés |
|---|---|
| Sprint préparatoire 1 : 2–15 novembre 2026 | Corpus, TF-IDF et comparaison du laboratoire, commit du 7 novembre |
| Sprint préparatoire 2 : 16–29 novembre | Banc ONNX, commit du 28 novembre |
| Iteration 1 : 30 novembre–13 décembre | Recherche, filtres, interface, index, CI/CD et premier déploiement |
| Iteration 2 : 14–27 décembre | Enrichissement de l'évaluation, suivi, mesures et vérifications restantes |
| Iterations 3 et 4 : 28 décembre–24 janvier | Périodes conservées ; leur contenu reste à planifier si nécessaire |

Les tâches d'implémentation vérifiées sont fermées avec leurs preuves. Les
stories mises en cours lors de cette reconstruction restent actives en attendant
la revue et l'acceptation. Les quatre stories CI/CD déjà fermées ont conservé
leur état ; leur acceptation formelle n'a pas été vérifiée ici. Les heures
historiques ne sont pas reconstituées à partir des commits.
Les 32 tests ciblés du recommandeur, des filtres et de l'interface ont réussi
sur une copie du commit examiné.

### Vue d'ensemble du calendrier

Dans **Boards → Delivery Plans → PickFilm — Plan général**, le
[plan général](https://grupomadis.visualstudio.com/PickFilm/_deliveryplans/plan/4d8340e8-fa0a-43a5-877c-19770e604e52)
présente les six itérations sur une ligne du temps, avec une ligne pour les
features et une autre pour les stories. Les stories apparaissent dans le
calendrier lorsqu'elles sont affectées à une itération.

Dans **Boards → Sprints → Iteration 2 → Analytics**, le burndown présente une
tendance idéale et un seul point historique observé : les changements réalisés
le même jour ne créent pas une courbe réelle pour les jours précédents.
Les heures restantes comprennent des estimations indicatives à confirmer ; elles
ne représentent pas des heures réellement effectuées.

### Definition of Done

La [Definition of Done de l'équipe](https://grupomadis.visualstudio.com/PickFilm/_workitems/edit/174/)
est une référence commune à consulter avant de fermer une story. Elle demande
notamment de vérifier les critères d'acceptation, de revoir le travail, de
documenter les tests et les résultats, de traiter les bugs bloquants ou
critiques, de mettre à jour la documentation et d'obtenir l'acceptation du
product owner. Les exigences applicables de confidentialité, de performance et
d'exécution locale doivent également être vérifiées.

Les vérifications restantes comprennent les scores finis, la latence de bout
en bout sur la cible, les échanges réseau et le scénario de retour arrière.
La revue par un autre membre et l'acceptation du product owner restent à
documenter avant la fermeture des stories concernées.

## 9. Parcours de démonstration

1. Ouvrir le [projet PickFilm](https://grupomadis.visualstudio.com/PickFilm).
2. Dans **Boards → Backlogs**, choisir le niveau **Features** et développer les
   sept thèmes pour montrer leurs stories, notamment la chaîne CI/CD et MLOps.
3. Ouvrir une story pour présenter sa description, ses critères d'acceptation,
   son thème parent et son étiquette de rôle.
4. Présenter la Definition of Done et les critères de validation des stories.
5. Ouvrir Iteration 2 pour montrer les tâches et les affectations.
6. Ouvrir **Boards → Delivery Plans → PickFilm — Plan général** pour montrer
   la ligne du temps et les six sprints ; préciser que la répartition passée a
   été reconstituée.
7. Terminer en expliquant les indicateurs de réussite et la différence entre les
   objectifs du cahier des charges et les résultats effectivement mesurés.
