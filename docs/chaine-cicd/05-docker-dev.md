# Build et ⑤ Docker Dev — image et conteneur éphémère

> Cours : cahier03 (Docker et Kubernetes) et cahier02 (projet Flask). Étapes de la chaîne :
> 0 et 4. Statut : terminée.

## Rôle dans la chaîne

Le *build* produit **une seule image** contenant l'application et le modèle. La même
image, identifiée par le SHA du commit, est d'abord lancée dans un conteneur éphémère
(Docker Dev) pour des tests de fumée, puis promue telle quelle en production (⑥).
Entre les environnements, seules la configuration et les données changent, jamais le
code : c'est le principe « construire une fois, déployer partout ».

## Pourquoi dans PickFilm

- Aujourd'hui, la VM installe elle-même ses dépendances au moment de la mise à jour :
  la production peut différer de ce qui a été testé.
- Avec une image, ce qui est testé est exactement ce qui est déployé, modèle compris
  (le fichier ONNX est vérifié par son empreinte SHA-256 au moment du *build*).

## Entrées → sorties

| Entrées | Sorties |
|---|---|
| Code de la branche, `requirements.txt` | Image `ghcr.io/jrmora/jaimetv:<sha>` |
| Modèle ONNX et tokeniseur (empreintes fixées dans `semantic.py`) | Conteneur Docker Dev démarré dans le runner |
| Catalogue figé (DVC) → catalogue d'essai | Résultat des tests de fumée (résumé de l'exécution) |

## Fichiers

- [`Dockerfile`](../../Dockerfile) : image application + modèle, Gunicorn sur le port 5050.
- [`.dockerignore`](../../.dockerignore) : exclut les données, secrets et fichiers de
  développement.
- [`chaine/docker/preparer_modele.py`](../../chaine/docker/preparer_modele.py) :
  télécharge le modèle pendant le *build* et vérifie l'empreinte SHA-256 de chaque fichier.
- [`chaine/docker/catalogue_essai.py`](../../chaine/docker/catalogue_essai.py) : construit
  le catalogue d'essai de Docker Dev (les 300 films et 100 séries les plus votés du
  catalogue figé) et l'indexe pour l'IA avec le modèle de l'image.
- [`chaine/docker/tests_fumee.py`](../../chaine/docker/tests_fumee.py) : tests de fumée
  HTTP du conteneur et résumé de l'exécution.
- Tâche *Image et Docker Dev* du workflow
  [`integration-continue.yml`](../../.github/workflows/integration-continue.yml).

## Docker Dev dans GitHub Actions

Après les tests et l'évaluation du modèle, la tâche *Image et Docker Dev* :

```mermaid
flowchart LR
    A[Build de l'image<br/>cache GitHub Actions] --> B[Catalogue d'essai<br/>construit et indexé<br/>par l'image]
    B --> C[Conteneur Docker Dev<br/>état healthy]
    C --> D[Tests de fumée]
    D -->|main seulement| E[Publication GHCR<br/>:sha et :main]
```

| Test de fumée | Vérifie |
|---|---|
| `/health` | Le serveur répond |
| `/movies` | Le catalogue s'affiche (au moins une fiche) |
| `/pick` | La page de l'IA s'affiche |
| IA : description libre | Le modèle est utilisé : tri « por parecido », au moins une fiche, aucune note ⚠ |
| IA : genre et thème | Les filtres sont compris (« Género: comedia ») |
| Recherche par titre | La recherche classique trouve « Interstellar » |
| Journal des requêtes | Les requêtes IA sont enregistrées dans `pick_log` (données de ⑦) |
| Journaux du conteneur | Aucune trace d'erreur Python |

L'image n'est construite qu'une fois : celle qui passe les tests de fumée est celle qui est
publiée, sous deux étiquettes : le SHA du commit (immuable, utilisé par le déploiement de
l'étape 5) et `main` (la dernière). Sur les autres branches, l'image est construite et
testée, mais pas publiée (voir [decisions.md](decisions.md), D12).

Choix de l'image :

| Choix | Raison |
|---|---|
| `python:3.12-slim` | Même version de Python que la VM ; ONNX Runtime n'existe pas encore pour Python 3.15 |
| Modèle intégré à l'image | Ce qui est évalué est exactement ce qui est déployé |
| Gunicorn, 1 *worker*, 4 *threads* | Même configuration qu'en production (un seul processus charge le modèle) |
| Utilisateur `pickfilm` (UID 10001) | Le conteneur ne tourne pas en *root* |
| Volume `/donnees` | Le catalogue SQLite survit au remplacement du conteneur |
| `HEALTHCHECK` sur `/health` | Docker sait si l'application répond (base du retour arrière à l'étape 5) ; route légère, sans authentification ni SQL |

## Comment l'exécuter

*Build* local (le contexte `modeles` est facultatif ; voir « Difficultés ») :

```bash
docker build --build-context modeles=models -t pickfilm:local .
docker run -d --name pickfilm -p 127.0.0.1:5090:5050 -v "$PWD/donnees:/donnees" pickfilm:local
```

L'application est alors sur <http://127.0.0.1:5090/>. Docker Dev comme dans GitHub
Actions, avec le catalogue d'essai (catalogue figé récupéré par `chaine/dvc/dvc.sh pull`) :

```bash
mkdir -p /tmp/donnees-dev && chmod 777 /tmp/donnees-dev
docker run --rm -v "$PWD/donnees/reference:/reference:ro" -v /tmp/donnees-dev:/donnees \
  --entrypoint python pickfilm:local -m chaine.docker.catalogue_essai
docker run -d --name pickfilm-dev -p 127.0.0.1:5090:5050 -v /tmp/donnees-dev:/donnees pickfilm:local
python3 chaine/docker/tests_fumee.py --image pickfilm:local
```

## Comment vérifier

Mesures sur le poste de développement (Mac, processeur ARM, 4 décembre 2026), avec une
copie du catalogue (8 963 titres) :

| Mesure | Résultat |
|---|---|
| Taille de l'image | 729 Mo |
| État du conteneur | `healthy` en moins de 10 s |
| Indexation IA complète dans le conteneur | 8 963 / 8 963 titres |
| Mémoire du processus Gunicorn (modèle chargé, après indexation et requêtes) | 380 Mio, pic 384 Mio |
| `/pick` « comedias de navidad » (premier appel, chargement du modèle) | 1,8 s, 20 cartes |
| `/pick` « parecido a shrek », « Tom Hanks » | 0,2 s, 20 cartes |

Docker Dev sur le poste (8 décembre 2026) : catalogue d'essai de 400 titres indexé dans
l'image en 15 s, conteneur `healthy`, 8 tests de fumée réussis (IA : 0,5 s au premier
appel, puis moins de 30 ms), 269 Mio de mémoire.

La mémoire est du même ordre que sans Docker sur la VM (≈ 346 Mio, pic ≈ 397 Mio) : le
conteneur lui-même n'ajoute presque rien. Reste à mesurer le démon Docker sur la VM
(voir [06-docker-prod.md](06-docker-prod.md)).

## Difficultés rencontrées et solutions

- **L'IA peut « répondre » sans modèle** : sans fichier de modèle, l'application ne plante
  pas ; elle se rabat sur les titres les plus votés avec une note ⚠. Une première version
  des tests de fumée passait donc même avec un dossier de modèle inexistant (essai
  volontaire avec `IPTV_MODEL_DIR=/inexistant`). Le test exige désormais le tri « por
  parecido » et l'absence de note ⚠ ; il échoue bien dans ce cas.
- **Catalogue de test** : le vrai `catalog.db` contient des données privées (fournisseur
  IPTV) et ne peut pas aller dans GitHub Actions. Le catalogue d'essai est reconstruit à
  partir du catalogue figé (données publiques de TMDB) ; un test vérifie que le texte lu
  par l'IA est identique à celui du catalogue figé.

- **Téléchargement du modèle bloqué par le réseau du poste** : le réseau d'entreprise
  intercepte les certificats TLS et Hugging Face est refusé pendant le *build*.
  Solution : une étape `modeles` vide par défaut, remplaçable par les fichiers déjà
  téléchargés (`--build-context modeles=models`). Les fichiers sont toujours vérifiés par
  leur empreinte : le *build* échoue s'ils diffèrent du modèle attendu. Dans GitHub
  Actions, le téléchargement direct fonctionne.
- **Import du script de préparation** : lancé depuis `chaine/docker/`, il ne trouvait pas
  `semantic.py` ; corrigé avec `PYTHONPATH=/app`.
- **Modèle illisible dans l'image construite sur la VM** (HTTP 500,
  `PermissionError`) : sur la VM, le dossier `models/` n'est lisible que par son
  propriétaire, et Docker conserve ces permissions en copiant le contexte `modeles`. Le
  conteneur tourne avec un utilisateur non privilégié et ne pouvait pas lire le modèle.
  Solution : permissions fixées à la copie (`COPY --chmod=755`). Reproduit et validé sur
  le poste avec des permissions 700/600. Une première correction par `chmod -R` dans une
  couche suivante faisait passer l'image de 724 à 922 Mo : Docker dupliquait le modèle
  dans la nouvelle couche.
- **Vérification de santé trop lourde** : elle interrogeait `/`, qui redirige vers la
  liste des films (1,6 à 4,6 s sur la VM) ; elle échouait par dépassement du délai, et
  Gunicorn, processus principal du conteneur, signalait ces processus de vérification
  comme des *workers* terminés (« Worker exited with code 1 »). Solution : route
  `/health` qui répond sans authentification ni requête SQL, délai de 10 s.

## Lien avec le cours

Le cahier03 construit une image Flask et la lance avec `docker run`. PickFilm ajoute
le serveur Gunicorn, un utilisateur non privilégié, la vérification de santé et la
publication de l'image dans un registre. Les autres schémas du cours montrent aussi
l'application et le modèle dans deux conteneurs séparés (ports 80 et 8080) ; ce choix
est discuté dans [decisions.md](decisions.md).
