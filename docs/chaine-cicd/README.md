# Chaîne CI/CD de PickFilm

Cours 420-A61-BB, *Préparation de la solution d'IA pour la mise en production*.

PickFilm est une application web Flask qui présente un catalogue IPTV de films et de
séries enrichi avec TMDB. Sa page **Pick film with AI** recommande des titres à partir
d'une description en espagnol, à l'aide d'un modèle sémantique (MiniLM multilingue
quantifié INT8, exécuté avec ONNX Runtime) et de filtres déterministes.

Ce dossier documente la chaîne d'intégration et de déploiement continus de l'application,
composante par composante, dans l'ordre du schéma vu en classe (①→⑦).

## Besoin

- Chaque changement (code, poids du recommandeur, modèle, données d'évaluation) doit être
  **testé, évalué et déployé** de façon automatique, reproductible et traçable.
- La qualité des recommandations doit être **mesurée** avant la mise en production, et
  une régression doit **bloquer** le déploiement.
- Une fois en production, il faut **suivre la dérive** des données réelles par rapport
  aux données de développement.

Situation de départ : déploiement « maison » sur une VM Oracle (bouton *Actualizar* de
l'application : `git pull`, tests, redémarrage du service systemd, retour arrière en cas
d'échec). Aucun versionnement des données, aucune mesure de la qualité du modèle,
aucun suivi en production.

## Vue d'ensemble

```mermaid
flowchart LR
  poste["Poste du développeur"]
  subgraph CI["Intégration continue"]
    direction TB
    github["② GitHub<br/>gestionnaire de code source"]
    dvc["① DVC<br/>données et modèle versionnés"]
    depot[("Dépôt de données<br/>stockage objet Oracle")]
    actions["③ GitHub Actions<br/>tests, évaluation, build"]
    mlflow["④ MLflow<br/>métriques + modèle"]
    build["Build<br/>image Docker (GHCR)"]
  end
  subgraph CD["Déploiement continu"]
    direction TB
    dockerDev["⑤ Docker Dev<br/>conteneur éphémère, tests de fumée"]
    dockerProd["⑥ Docker Prod<br/>VM Oracle"]
    evidently["⑦ Evidently<br/>rapport de dérive"]
  end
  utilisateurs(["Utilisateurs<br/>données en direct"])

  poste -- push --> github
  github <--> dvc
  dvc <--> depot
  github -- déclenche --> actions
  actions --> mlflow
  actions --> build
  build -- statut + rapport CML --> github
  build --> dockerDev
  dockerDev -- approbation manuelle --> dockerProd
  utilisateurs --> dockerProd
  dockerProd -- requêtes journalisées --> evidently
```

| # | Composante | Rôle dans PickFilm | Page |
|---|---|---|---|
| ① | DVC ↔ dépôt de données (stockage objet Oracle) | Versionne le jeu d'évaluation, l'extrait du catalogue de référence, l'index des plongements (*embeddings*) et le modèle ONNX. GitHub Actions les récupère avec `dvc pull`. | [01-dvc.md](01-dvc.md) |
| ② | GitHub (gestionnaire de code source) | Branches et *pull requests*, branche `main` protégée. Le *push* déclenche toute la chaîne. | [02-github.md](02-github.md) |
| ③ | GitHub Actions | Orchestre la chaîne : tests, `dvc pull`, évaluation, *build* et image. Renvoie le résultat à GitHub (vérification de la PR et rapport CML avec les métriques). | [03-github-actions.md](03-github-actions.md) |
| ④ | MLflow (historique dans le stockage objet Oracle) | Journalise les paramètres, les métriques et le modèle de chaque exécution. La barrière de qualité compare les résultats à la référence (*baseline*). | [04-mlflow.md](04-mlflow.md) |
| Build | *Build* Docker | Image application + modèle, publiée dans GHCR avec l'identifiant (SHA) du commit. | [05-docker-dev.md](05-docker-dev.md) |
| ⑤ | Docker Dev | L'image est lancée dans GitHub Actions (conteneur éphémère) avec le catalogue de test. Tests de fumée : le conteneur démarre, `/pick` répond et l'IA répond. | [05-docker-dev.md](05-docker-dev.md) |
| ⑥ | Docker Prod | Après approbation manuelle, Oracle télécharge la même image et la démarre avec le vrai `catalog.db` dans un volume. Il reçoit les données en direct (les vraies requêtes des utilisateurs). | [06-docker-prod.md](06-docker-prod.md) |
| ⑦ | Evidently | Compare les requêtes et les résultats journalisés en production avec ceux de référence. Produit le rapport de suivi de la dérive. | [07-evidently.md](07-evidently.md) |

Les choix d'architecture et leurs alternatives sont dans [decisions.md](decisions.md),
et le scénario de démonstration dans [demo.md](demo.md). La conversation de travail
avec l'assistant qui a servi à construire la chaîne est dans [conversation.md](conversation.md).

## D'un push à la production

```mermaid
sequenceDiagram
  actor Dev as Développeur
  participant GH as ② GitHub
  participant GA as ③ GitHub Actions
  participant DVC as ① DVC (Oracle)
  participant ML as ④ MLflow (Oracle)
  participant REG as GHCR
  participant PROD as ⑥ Oracle (Docker Prod)

  Dev->>GH: push d'une branche, pull request
  GH->>GA: déclenche le workflow
  GA->>GA: tests unitaires (Python, JavaScript)
  GA->>DVC: dvc pull (jeu d'évaluation, catalogue de référence, modèle)
  GA->>ML: évaluation : paramètres, métriques, modèle
  GA->>GA: barrière de qualité (comparaison avec la référence)
  GA->>REG: build et publication de l'image (tag = SHA)
  GA->>GA: ⑤ Docker Dev : conteneur éphémère, tests de fumée
  GA-->>GH: statut de la PR + rapport CML
  Dev->>GH: fusion dans main
  GH->>GA: workflow de déploiement
  GA-->>Dev: demande d'approbation (environnement production)
  Dev->>GA: approbation manuelle
  GA->>PROD: déploiement de l'image (même SHA)
  PROD-->>GA: vérification de santé (sinon retour à l'image précédente)
```

## Où tourne chaque élément

```mermaid
flowchart TB
  subgraph Mac["Poste du développeur (macOS)"]
    code["Code + DVC"]
    composeLocal["Docker Dev local<br/>(docker compose)"]
    interfaceMlflow["Interface MLflow<br/>(Docker, à la demande)"]
  end
  subgraph GitHubCloud["GitHub"]
    depotCode["Dépôt jrmora/jaimetv"]
    runners["Runners GitHub Actions<br/>(Docker Dev éphémère)"]
    ghcr["GHCR<br/>images Docker"]
    pages["GitHub Pages<br/>documentation et rapports"]
  end
  subgraph Stockage["Stockage objet Oracle (seau pickfilm-chaine)"]
    remoteDvc["Remote DVC"]
    serveurMlflow["Historique MLflow"]
  end
  subgraph Oracle["VM Oracle (1 Gio de RAM, 2 cœurs)"]
    caddy["Proxy HTTPS (Caddy)"]
    conteneur["Conteneur PickFilm<br/>(Gunicorn + modèle)"]
    volume[("Volume : catalog.db,<br/>configuration privée")]
    secours["Service systemd<br/>(secours)"]
  end

  code --> depotCode
  code <--> remoteDvc
  depotCode --> runners
  runners <--> remoteDvc
  runners --> serveurMlflow
  runners --> ghcr
  runners --> pages
  ghcr --> conteneur
  interfaceMlflow --> serveurMlflow
  caddy --> conteneur
  conteneur --- volume
```

## Environnements

| Environnement | Où | Données | Rôle |
|---|---|---|---|
| Développement | Poste du développeur | Copie locale du catalogue | Écrire et essayer le code, lancer les expériences |
| ⑤ Docker Dev | Runner GitHub Actions, éphémère | Extrait du catalogue versionné avec DVC | Vérifier que l'image construite démarre et répond (« pilote ») |
| ⑥ Docker Prod | VM Oracle | Vrai catalogue, requêtes réelles | Servir les utilisateurs ; source des données de suivi |

## Avancement

| Étape | Contenu | Statut |
|---|---|---|
| 0 | Documentation, Dockerfile, mesure de la mémoire de Docker sur Oracle | Terminée : Docker tient dans la VM |
| 1 | ②③ Protection de `main`, workflow de tests à chaque *push* | Terminée |
| 2 | ① Jeu d'évaluation validé (24 requêtes, 314 titres pertinents ; 27 requêtes et 343 titres pertinents depuis le 15 décembre), extrait du catalogue, *remote* DVC ; journalisation des requêtes en production | Terminée |
| 3 | ④ Script d'évaluation, MLflow, référence, barrière de qualité, rapport CML | Terminée |
| 4 | Build + ⑤ Docker Dev : image dans GHCR, conteneur éphémère, tests de fumée | Terminée |
| 5 | ⑥ Docker Prod : déploiement sur Oracle avec approbation manuelle, vérification de santé, retour arrière | Terminée |
| 6 | ⑦ Evidently : rapport de dérive planifié, publication sur GitHub Pages | Terminée |
| 7 | Scénario de démonstration et présentation | À faire |

Échéances : présentation de la chaîne CI/CD le 15 janvier 2027 ; présentation finale
du projet de synthèse (420-A62) le 17 février 2027.

## Conventions

- Le code propre à la chaîne (workflows, scripts d'évaluation et de suivi, rapports)
  est écrit en français. L'application existante garde ses conventions (code en anglais,
  interface en espagnol, anglais et français).
- Les fichiers imposés par les outils restent à leur place habituelle :
  `.github/workflows/`, `Dockerfile`, `.dvc/`, `dvc.yaml`.
- Aucun secret dans le dépôt : identifiants dans les secrets GitHub, configuration privée
  uniquement sur la VM.
