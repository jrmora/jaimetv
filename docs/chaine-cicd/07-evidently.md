# ⑦ Evidently — suivi de la dérive en production

> Cours : présentation « Surveillance de modèles en production » (cours 11). Étapes de la
> chaîne : 2 (journalisation) et 6. Statut : terminée.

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

## Suivi quotidien (étape 6)

```mermaid
flowchart LR
    A[Workflow planifié<br/>chaque jour] -->|SSH, clé limitée<br/>à l'export| B[VM Oracle<br/>pick_log en lecture seule]
    B -->|journal JSON<br/>mémoire du runner| C[Caractéristiques<br/>des requêtes]
    D[(Jeu d'évaluation<br/>DVC)] --> C
    C --> E[Evidently<br/>DataDriftPreset]
    E --> F[GitHub Pages<br/>index.html, derive.html]
    E -->|dérive| G[Issue GitHub]
```

**Référence** : les 43 requêtes du jeu d'évaluation (27 sémantiques, 16 structurées),
analysées avec le code actuel et aiguillées comme dans `/pick` (IA ou recherche par titre).
C'est sur elles que le modèle a été validé (④). **Production** : les requêtes des
30 derniers jours (premières pages seulement).

| Caractéristique | Type | Calcul |
|---|---|---|
| `longueur`, `mots` | numérique | Longueur de la requête, en caractères et en mots |
| `mode` | catégorie | IA ou recherche par titre |
| `intention` | catégorie | « parecido a », description libre, filtres seulement, recherche par titre |
| `types` | catégorie | Films, séries, les deux |
| `genres`, `themes`, `plateformes` | numérique | Nombre de genres (inclus ou exclus), de thèmes, de plateformes compris |
| `periode`, `duree`, `non_vu`, `enfants` | catégorie | Années, durée, « no visto », « para niños » demandés |

Un contrat vérifié par un test garantit que les filtres de la référence ont exactement la
forme de ceux que `/pick` enregistre.

**Verdict** : Evidently teste chaque colonne (Kolmogorov-Smirnov ou khi-deux sur de petits
échantillons). Il y a dérive si au moins 50 % des colonnes ont dérivé, et seulement à partir
de 10 requêtes : en dessous, le rapport est publié sans alerte. Une dérive ouvre une issue
« Dérive détectée en production » (ou la commente si elle est déjà ouverte).

**Indicateurs de service** (sans référence, publiés à côté) : part des requêtes traitées par
l'IA et classées par le modèle, requêtes sans résultat, erreurs, latence médiane et p95,
score moyen du premier titre, et le signal indirect de pertinence.

## Fichiers

| Fichier | Rôle |
|---|---|
| [`.github/workflows/suivi-production.yml`](../../.github/workflows/suivi-production.yml) | Workflow planifié : export, rapport, issue en cas de dérive, publication sur GitHub Pages |
| [`chaine/production/exporter_journal.sh`](../../chaine/production/exporter_journal.sh) | Script installé sur la VM : lit `pick_log` (et les titres vus ou mis dans « Ma liste ») en lecture seule |
| [`chaine/suivi/caracteristiques.py`](../../chaine/suivi/caracteristiques.py) | Caractéristiques des requêtes, pour la référence et pour la production |
| [`chaine/suivi/rapport.py`](../../chaine/suivi/rapport.py) | Indicateurs, rapport Evidently, site statique, résumé et alerte |
| [`chaine/suivi/requirements.txt`](../../chaine/suivi/requirements.txt) | Evidently et ses contraintes, en plus de l'application |

## Comment l'exécuter

Automatiquement chaque jour (11 h 17 UTC). Manuellement : *Actions* → *Suivi de la
production* → *Run workflow*, avec la période voulue. Sur le poste, avec un export :

```bash
pip install -r chaine/suivi/requirements.txt
PYTHONPATH=. python -m chaine.suivi.rapport --journal journal.json --site site
```

Installation (une fois) : copier `exporter_journal.sh` dans `~/pickfilm-deploiement/` sur
la VM ; ajouter une deuxième clé dans `~/.ssh/authorized_keys` avec
`command="/home/ubuntu/pickfilm-deploiement/exporter_journal.sh",restrict` ; dans GitHub,
environnement `suivi` (branche `main`, sans approbation) avec le secret `PROD_SUIVI_CLE`,
variables `PROD_HOTE` et `PROD_SSH_HOTES_CONNUS`, et *Pages* → source *GitHub Actions*.

## Comment vérifier

- Page publiée : `https://jrmora.github.io/jaimetv/` (résumé) et `derive.html` (détail).
- Résumé de chaque exécution dans l'onglet *Actions* ; issue ouverte en cas de dérive.
- Essais sur le poste (11 décembre 2026) avec un catalogue d'essai et 26 requêtes envoyées à
  l'application : export, rapport, aucune requête brute dans le site publié. Résultat :
  36 % des colonnes en dérive (longueur, mots, intention, types), donc pas de dérive. Avec
  15 recherches par titre très courtes : 64 %, dérive détectée et alerte.
- En production : premier rapport le 12 décembre 2026 (4 requêtes, « données
  insuffisantes ») ; rapport quotidien depuis. Le 16 décembre : 14 requêtes, 42 % des colonnes
  en dérive (longueur, mots, genres, intention, période), donc pas de dérive ; latence médiane
  5,1 s et p95 24,5 s, alors que la même image répond en quelques dizaines de ms dans GitHub
  Actions.
- Commandes refusées par le script d'export : `bash -i`, `exporter 9999`, `exporter 30; id`.

## Difficultés rencontrées et solutions

- **Evidently 0.7 incompatible avec pandas 3** : l'import échoue
  (`infer_dtype_from_object` retiré de pandas). Le suivi fixe `pandas<3` dans ses propres
  dépendances ; l'application n'est pas touchée.
- **Seuil de dérive selon la méthode** : Evidently compare une p-value (petits
  échantillons) ou une distance de Wasserstein (grands échantillons) à son seuil, dans des
  sens opposés. Le script lit la méthode et le seuil dans le nom de chaque métrique.
- **Avertissements de scipy** : une catégorie absente de la référence (par exemple la
  recherche par titre) provoque une division par zéro dans le khi-deux ; le test reste
  valable et l'avertissement est masqué.
- **Confidentialité** : le dépôt et GitHub Pages sont publics. Le journal brut reste dans la
  mémoire du runner ; seules des caractéristiques et des indicateurs agrégés sont publiés
  (D14).

## Lien avec le cours

La présentation du cours génère un rapport `DataDriftPreset` entre des données
d'entraînement et de production. PickFilm l'exécute dans un workflow planifié de
GitHub Actions plutôt que dans le conteneur de production, pour ne pas consommer la
mémoire de la VM (voir [decisions.md](decisions.md)).
