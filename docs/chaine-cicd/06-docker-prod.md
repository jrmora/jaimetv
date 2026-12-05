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

Résultats : à compléter.

## Fichiers

À compléter à l'étape 5.

## Comment l'exécuter

À compléter à l'étape 5.

## Comment vérifier

À compléter à l'étape 5.

## Difficultés rencontrées et solutions

- **Le déploiement de secours refusait les fichiers de la chaîne** : le bouton
  *Actualizar* rejette tout fichier caché dans le paquet `git archive`, par sécurité. Les
  fichiers des outils (`.dockerignore`, puis `.github/`, `.dvc/`) l'auraient bloqué, et
  il installait la liste de `git ls-tree` au lieu du contenu du paquet. Solution : ces
  fichiers sont marqués `export-ignore` dans [`.gitattributes`](../../.gitattributes),
  `updater.py` installe exactement le contenu du paquet, et un test vérifie que le paquet
  du dépôt ne contient aucun fichier caché.

## Lien avec le cours

Le cahier03 déploie l'image sur Kubernetes avec plusieurs réplicas. Sur une VM de 1 Gio,
Kubernetes n'est pas réaliste ; PickFilm déploie un seul conteneur avec Docker
(voir [decisions.md](decisions.md)).
