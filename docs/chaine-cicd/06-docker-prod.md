# ⑥ Docker Prod — déploiement sur la VM Oracle

> Cours : cahier03 (cours 05). Étapes de la chaîne : 0 (mesure) et 5. Statut : à faire.

## Rôle dans la chaîne

Après approbation manuelle, la VM Oracle télécharge l'image validée (même SHA que dans
Docker Dev) et la démarre avec les données et la configuration de production. C'est
l'environnement qui reçoit les données en direct (les vraies requêtes des utilisateurs).

## Pourquoi dans PickFilm

- Le déploiement actuel (service systemd et bouton *Actualizar*) installe le code et les
  dépendances directement sur la VM. Il est conservé comme solution de secours.
- Avec Docker, le déploiement se réduit à changer d'image, et le retour arrière à
  relancer l'image précédente.

## Entrées → sorties

| Entrées | Sorties |
|---|---|
| Image validée dans GHCR | Application en production derrière le proxy HTTPS |
| Volume : `catalog.db`, configuration privée | Vérification de santé ; sinon retour à l'image précédente |
| Approbation manuelle (environnement GitHub « production ») | Requêtes journalisées pour Evidently (⑦) |

## Contraintes de la VM

VM Oracle de 1 Gio de RAM et 2 cœurs. Mesures avant Docker : application avec le modèle
chargé ≈ 346 Mio, pic ≈ 397 Mio, mémoire disponible ≈ 414 Mio. La mémoire ajoutée par
Docker doit être mesurée avant de l'adopter (étape 0).

## Mesure de la mémoire avant d'adopter Docker (étape 0)

Script : [`chaine/mesures/mesurer_docker_oracle.sh`](../../chaine/mesures/mesurer_docker_oracle.sh).
Il construit l'image sur la VM, arrête le service quelques minutes, lance le conteneur
sur une copie du catalogue, envoie trois requêtes IA, mesure la mémoire (système,
Gunicorn, `dockerd`, `containerd`) puis relance le service, même en cas d'erreur.

Procédure sur la VM :

```bash
sudo apt-get install -y docker.io docker-buildx
git clone --branch chaine/etape-0-docs-docker https://github.com/jrmora/jaimetv.git ~/pickfilm-mesure
cd ~/pickfilm-mesure
bash chaine/mesures/mesurer_docker_oracle.sh
```

Résultats (6 décembre 2026, commit `fd00a04`) :

| Mesure sur la VM | Sans Docker (systemd) | Avec Docker |
|---|---|---|
| Processus Gunicorn, modèle chargé | 346 Mio, pic 397 Mio | 358 Mio, pic 402 Mio |
| Démon Docker (`dockerd` + `containerd` + `containerd-shim`) | — | ≈ 105 Mio au repos ; ≈ 51 Mio sous pression mémoire (le noyau récupère ses pages inactives) |
| Mémoire disponible, tout en marche | ≈ 414 Mio | ≈ 400 Mio |
| *Swap* utilisée | — | 149 Mo, stable |
| Requêtes IA (« comedias de navidad », « parecido a shrek », requête descriptive) | — | HTTP 200, 20 cartes chacune |

**Conclusion** : Docker tient dans la VM. Le conteneur consomme autant que l'application
sans Docker, et le démon ne retire qu'environ 15 Mio de marge réelle. Le plan B (instance
ARM) n'est pas nécessaire.

**À vérifier avant la mise en production (étape 5)** : latence à froid élevée dans le
conteneur (18 s pour la première requête, chargement du catalogue en mémoire ; 8 s pour
la requête descriptive, surtout du temps SQLite). Hypothèse non mesurée : la copie du
catalogue venait d'être créée et n'était pas dans le cache du système. À comparer avec
le service actuel sur les mêmes requêtes.

## Fichiers

À compléter à l'étape 5.

## Comment l'exécuter

À compléter à l'étape 5.

## Comment vérifier

À compléter à l'étape 5.

## Difficultés rencontrées et solutions

- **Première mesure faussée** : deux requêtes sur trois ont échoué (HTTP 500) et le
  modèle n'a jamais été chargé ; le script supprimait le conteneur, et ses journaux avec.
  Le conteneur a été relancé à la main pour lire la trace (`PermissionError` sur le
  modèle, voir [05-docker-dev.md](05-docker-dev.md)), et le script enregistre désormais
  les derniers journaux du conteneur dans le rapport.
- **Le déploiement de secours refusait les fichiers de la chaîne** : le bouton
  *Actualizar* rejette tout fichier caché dans le paquet `git archive`, par sécurité. Les
  fichiers des outils (`.dockerignore`, puis `.github/`, `.dvc/`) l'auraient bloqué, et
  il installait la liste de `git ls-tree` au lieu du contenu du paquet. Solution : ces
  fichiers sont marqués `export-ignore` dans [`.gitattributes`](../../.gitattributes),
  `updater.py` installe exactement le contenu du paquet, et un test vérifie que le paquet
  du dépôt ne contient aucun fichier caché.
- **Une mise à jour de `updater.py` ne s'applique qu'à la mise à jour suivante** : le
  premier clic sur *Actualizar* après cette correction a échoué (« Se restauró el código
  anterior ») parce que c'est l'ancien `updater.py`, déjà chargé en mémoire, qui installait
  le nouveau code ; il cherchait les fichiers désormais exclus du paquet. Le deuxième clic,
  exécuté par le nouveau `updater.py`, a réussi. Toute modification du mécanisme de
  déploiement doit donc rester compatible avec l'ancienne version pendant une mise à jour.
  L'image Docker supprime ce problème : le code qui déploie n'est plus dans l'application.

## Lien avec le cours

Le cahier03 déploie l'image sur Kubernetes avec plusieurs réplicas. Sur une VM de 1 Gio,
Kubernetes n'est pas réaliste ; PickFilm déploie un seul conteneur avec Docker
(voir [decisions.md](decisions.md)).
