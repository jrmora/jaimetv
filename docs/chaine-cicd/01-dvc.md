# ① DVC — versionnement des données et du modèle

> Cours : cahier05 (cours 06). Étape de la chaîne : 2. Statut : terminé.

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

## Données versionnées

| Fichier | Contenu | Produit par |
|---|---|---|
| `donnees/reference/catalogue.json.gz` | Extrait du catalogue : 8 963 titres, uniquement des données publiques TMDB ; identifiants du fournisseur remplacés par `<type>-<id TMDB>` ; empreinte SHA-256 vérifiée au chargement | `python -m chaine.evaluation.extraire_catalogue --db catalog.db` |
| `donnees/evaluation/requetes.json` | 16 requêtes structurées avec l'interprétation attendue, 27 requêtes sémantiques (9 descriptions, 8 « parecido a », 10 thèmes) ; `t09`, `s13`, `t10`, `s14` ajoutées le 14 décembre 2026, `d09`, `s15`, `s16` le 15 (voir [04-mlflow.md](04-mlflow.md)) | Rédigé et relu à la main |
| `donnees/evaluation/jugements.json` | Titres pertinents de chaque requête sémantique, choisis par l'expert du domaine | Page d'annotation |

Les vecteurs ne sont pas versionnés : l'évaluation les recalcule avec le modèle de l'image
évaluée (cache local dans `donnees/cache/`, ignoré par Git).

### Constitution du jeu d'évaluation

Une recommandation n'a pas de valeur réelle observable (cas 3 vu en classe) : un expert
du domaine décide quels titres conviennent à chaque requête. Pour ne pas récompenser
uniquement le modèle actuel, les candidats à juger viennent de sources indépendantes
(*pooling*) :

| Source | Candidats | Rôle |
|---|---|---|
| Modèle actuel (`Recommender`) | 12 premiers | Ce que l'application montre |
| Recherche par mots-clés BM25 ([`recherche_mots_cles.py`](../../chaine/evaluation/recherche_mots_cles.py)) | 12 premiers, avec les mêmes filtres stricts | Système indépendant ; sert aussi de *baseline* à l'étape 3 |
| Recommandations TMDB (requêtes « parecido a ») | 8 premières présentes dans le catalogue | Avis externe |

Les candidats (24 au plus par requête, 543 au total) sont mélangés : l'expert ne sait pas
d'où ils viennent. [`generer_candidats.py`](../../chaine/evaluation/generer_candidats.py)
écrit une page d'annotation autonome (cases à cocher, sauvegarde automatique dans le
navigateur, export de `jugements.json`).

## Fichiers

| Fichier | Rôle |
|---|---|
| [`chaine/evaluation/catalogue_fige.py`](../../chaine/evaluation/catalogue_fige.py) | Extrait, chargement vérifié, catalogue figé qui remplace la base SQLite auprès du recommandeur, calcul des vecteurs |
| [`chaine/evaluation/extraire_catalogue.py`](../../chaine/evaluation/extraire_catalogue.py) | Produit l'extrait à partir d'une copie de la base (jamais modifiée) |
| [`chaine/evaluation/generer_candidats.py`](../../chaine/evaluation/generer_candidats.py), [`annotation_modele.html`](../../chaine/evaluation/annotation_modele.html) | Candidats et page d'annotation |
| [`tests/test_chaine_evaluation.py`](../../tests/test_chaine_evaluation.py) | Tests de l'extrait, du catalogue figé et de BM25 (exigés par l'intégration continue) |

| [`chaine/evaluation/serveur_annotation.py`](../../chaine/evaluation/serveur_annotation.py) | Sert la page d'annotation sur `127.0.0.1:8765` et écrit chaque décision sur le disque (`jugements.json`) |
| [`chaine/dvc/dvc.sh`](../../chaine/dvc/dvc.sh) | Lance DVC sur le poste avec les identifiants lus dans le trousseau macOS |

## Dépôt distant (*remote*)

| Paramètre | Valeur |
|---|---|
| Service | Stockage objet Oracle Cloud (API compatible S3), niveau gratuit (20 Gio) |
| Emplacement | `s3://pickfilm-chaine/dvc` (seau privé, région `ca-montreal-1`) |
| Point d'accès | `https://axvhvnrnflqi.compat.objectstorage.ca-montreal-1.oraclecloud.com` (dans [`.dvc/config`](../../.dvc/config)) |
| Identifiants | Clé secrète client Oracle (*Customer Secret Key*) : trousseau macOS sur le poste, secrets du dépôt dans GitHub Actions ; jamais dans le dépôt |

## Comment l'exécuter

```bash
chaine/dvc/dvc.sh add donnees/evaluation/jugements.json   # suivre un nouveau fichier ou une nouvelle version
git add donnees/evaluation/jugements.json.dvc && git commit -m "…"
chaine/dvc/dvc.sh push                                    # envoyer le contenu vers le seau
chaine/dvc/dvc.sh pull                                    # récupérer les données d'un commit
```

## Comment vérifier

- `chaine/dvc/dvc.sh status -c` : « Cache and remote 'oracle' are in sync ».
- Aller-retour validé le 7 décembre 2026 : cache local et données supprimés, `dvc pull`,
  empreintes SHA-256 identiques pour les trois fichiers.

## Difficultés rencontrées et solutions

- **DagsHub fermé aux inscriptions** (« Registration is closed ») : le *remote* prévu
  n'était plus disponible. Remplacé par le stockage objet Oracle, déjà inclus dans le
  niveau gratuit du compte (voir [decisions.md](decisions.md), D3).
- **Annotation perdue** : la page ouverte comme fichier local (`file://`) n'enregistrait
  les décisions que dans le navigateur, invisibles pour la chaîne. Remplacée par un petit
  serveur local qui écrit chaque décision sur le disque ; les cinq premières requêtes ont
  été importées depuis un export.
- **Paquet du déploiement de secours** : `dvc add` crée des `.gitignore` dans `donnees/`,
  fichiers cachés refusés par le bouton *Actualizar* ; `donnees` est marqué
  `export-ignore` (les données ne servent pas à l'exécution) et exclu de l'image Docker.

## Comment l'exécuter

À compléter à l'étape 2.

## Comment vérifier

À compléter à l'étape 2.

## Difficultés rencontrées et solutions

À compléter à l'étape 2.

## Lien avec le cours

Le cahier05 utilise Google Drive comme *remote*. PickFilm utilise le stockage objet
Oracle (compatible S3) : accessible depuis GitHub Actions avec une simple paire de clés,
sans la connexion interactive de Google Drive (voir [decisions.md](decisions.md)).
