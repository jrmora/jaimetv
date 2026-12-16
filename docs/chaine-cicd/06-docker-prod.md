# ⑥ Docker Prod — déploiement sur la VM Oracle

> Cours : cahier03 (cours 05). Étapes de la chaîne : 0 (mesure) et 5. Statut : terminée.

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

| Fichier | Rôle |
|---|---|
| [`.github/workflows/deploiement-production.yml`](../../.github/workflows/deploiement-production.yml) | Workflow *Déploiement en production* : approbation, SSH vers la VM, vérification depuis Internet |
| [`chaine/production/deployer.sh`](../../chaine/production/deployer.sh) | Script installé sur la VM : pull, sauvegarde du catalogue, bascule, santé, retour arrière, secours |
| [`Dockerfile`](../../Dockerfile) (`PICKFILM_VERSION`) | Le commit de l'image, renvoyé par `/health` |

## Déploiement

```mermaid
sequenceDiagram
  participant CI as Intégration continue (main)
  participant GA as Déploiement en production
  actor J as Jaime
  participant VM as VM Oracle (deployer.sh)
  CI->>GA: réussite sur main (image :sha publiée)
  GA-->>J: approbation demandée (environnement production)
  J->>GA: approuve
  GA->>VM: ssh « deployer <sha> » (clé limitée au script)
  VM->>VM: docker pull, pendant que l'ancienne version sert encore
  VM->>VM: arrêt de l'ancienne version, sauvegarde de catalog.db
  VM->>VM: démarrage du conteneur, /health avec le bon SHA, 15 s sans redémarrage
  alt santé correcte
    VM-->>GA: RÉUSSI
    GA->>VM: https://…/health à travers Caddy : version = sha
  else échec
    VM->>VM: retour à la version précédente (conteneur ou service systemd)
    VM-->>GA: ÉCHEC (journaux du conteneur refusé)
  end
```

| Élément | Choix | Raison |
|---|---|---|
| Déclencheur | Fin réussie de *Intégration continue* sur `main` (`workflow_run`) ; lancement manuel avec un SHA | Seule une image qui a passé tous les contrôles peut partir ; le lancement manuel sert au retour arrière vers une version précise |
| Approbation | Environnement GitHub `production`, approbateur requis | Décision humaine avant la production (D4) |
| Secrets | Clé SSH dans un secret **de l'environnement** `production` | Elle n'est remise au runner qu'après l'approbation |
| Clé SSH | `command="…/deployer.sh",restrict` dans `authorized_keys` | Même volée, la clé ne lance que `deployer <sha>` ou `etat` : ni shell, ni redirection de ports (D13) |
| Empreinte de la VM | Variable `PROD_SSH_HOTES_CONNUS`, `StrictHostKeyChecking=yes` | Pas de confiance aveugle à la première connexion |
| Script de déploiement | Installé à la main sur la VM, hors dépôt | GitHub Actions ne peut pas le modifier, et un script qui se met à jour lui-même ne s'applique qu'à la fois suivante (voir *Difficultés*) |
| Bascule | Arrêt puis démarrage (quelques secondes d'interruption) | Deux versions avec le modèle (≈ 400 Mio chacune) ne tiennent pas dans 1 Gio : pas de *blue/green* |
| Données | Dossier `/home/ubuntu/catalogo-iptv` monté sur `/donnees` ; `config.local.json`, `tmdb.local.json`, `services.json` en lecture seule | Le conteneur et le service de secours utilisent le même catalogue |
| Utilisateur | `--user 1001:1001` (celui de `ubuntu`) | Les fichiers privés restent en `0600` |
| Redémarrage | `--restart unless-stopped`, service systemd désactivé | Après un redémarrage de la VM, le conteneur reprend le port 5050 |
| Sauvegarde | `catalog.db` copié avant chaque bascule (API SQLite), 3 copies gardées | Retour arrière des données si une version abîme le catalogue |
| Images gardées | La version en service et la précédente | Disque de la VM ; les autres restent dans GHCR |

## Comment l'exécuter

Installation sur la VM (une fois) : voir [Installation](#installation-sur-la-vm).
Ensuite, chaque fusion dans `main` déclenche le workflow ; l'approbation se donne dans
l'onglet *Actions* (bouton *Review deployments*) ou dans la page de l'exécution.

Retour arrière vers une version publiée : *Actions* → *Déploiement en production* →
*Run workflow*, avec le SHA voulu. Retour au service systemd, sur la VM :

```bash
~/pickfilm-deploiement/deployer.sh secours
```

### Installation sur la VM

1. Script : `mkdir -p ~/pickfilm-deploiement` puis copier `chaine/production/deployer.sh`
   dans `~/pickfilm-deploiement/deployer.sh` (exécutable).
2. Clé de déploiement (générée sur le poste, `ssh-keygen -t ed25519`) ajoutée à
   `~/.ssh/authorized_keys` avec la restriction :
   `command="/home/ubuntu/pickfilm-deploiement/deployer.sh",restrict ssh-ed25519 AAAA… pickfilm-deploiement`.
3. GitHub, *Settings* → *Environments* → `production` : approbateur requis, secret
   `PROD_SSH_CLE` (clé privée), variables `PROD_HOTE` et `PROD_SSH_HOTES_CONNUS`
   (`<hôte> ssh-ed25519 …`, tiré de `/etc/ssh/ssh_host_ed25519_key.pub` sur la VM).

## Comment vérifier

- `https://<hôte>/health` renvoie `{"status": "ok", "version": "<sha>"}` ; avec le service
  systemd, la version est absente.
- Sur la VM : `~/pickfilm-deploiement/deployer.sh etat` (version en service, cinq derniers
  déploiements) ; `sudo docker ps` ; sauvegardes dans `~/pickfilm-deploiement/sauvegardes/`.
- Essais sur le poste (8 décembre 2026), avec un faux service systemd et trois images
  (deux correctes, une qui plante) : systemd → V1 → V2 réussis (≈ 19 s d'interruption) ;
  V2 → V3 refusée en 3 s et V2 rétablie ; V2 → V2 sans bascule ; commandes SSH
  `bash -i`, `secours` et `deployer 1234; rm -rf /` refusées ; `secours` relance systemd.

- En production : premier déploiement le 8 décembre 2026 (`f2a88ff`, 39 s d'interruption,
  catalogue de 59 Mo sauvegardé), puis `d596db5`, `9b66003`, `e169c45`, `60e3077`, chacun après
  approbation. Le retour arrière automatique n'a pas eu à servir en production ; il a été
  essayé sur le poste.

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

- **Retour arrière lent face à une image qui plante** : avec `--restart unless-stopped`,
  Docker relance en boucle le conteneur défectueux ; il n'apparaît jamais « arrêté » et le
  script attendait tout le délai (3 min) avant de revenir en arrière. Il échoue désormais
  dès le premier redémarrage (3 s dans l'essai).
- **Le vrai catalogue ne quitte pas la VM** : les essais du script utilisent un catalogue
  d'essai et une configuration d'authentification fictive.

## Lien avec le cours

Le cahier03 déploie l'image sur Kubernetes avec plusieurs réplicas. Sur une VM de 1 Gio,
Kubernetes n'est pas réaliste ; PickFilm déploie un seul conteneur avec Docker
(voir [decisions.md](decisions.md)).
