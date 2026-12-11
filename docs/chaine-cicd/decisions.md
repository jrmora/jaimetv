# Décisions d'architecture

Chaque décision indique le contexte, les options étudiées, le choix et ses critères.
Elles alimentent la partie « choix d'une mise en service selon des critères » de la
présentation.

## D1. Hébergement : VM Oracle plutôt qu'une PaaS

- **Contexte** : l'application est déjà en production sur une VM Oracle (1 Gio de RAM,
  2 cœurs). Elle utilise SQLite, des tâches en arrière-plan (synchronisation, lots TMDB,
  indexation) et ONNX Runtime.
- **Options** : VM Oracle avec Docker ; PaaS à base de conteneurs (Railway, Render,
  Fly.io) ; plateforme *serverless* (Vercel).
- **Décision** : VM Oracle avec Docker.
- **Critères** :
  - Vercel ne convient pas : pas de disque persistant pour SQLite, pas de tâches en
    arrière-plan, taille de paquet limitée.
  - Une PaaS à conteneurs conviendrait techniquement, mais elle est payante ou limitée,
    et elle réalise elle-même le déploiement continu : il reste moins à construire et à
    démontrer.
  - La VM est gratuite, déjà mesurée, et permet de construire soi-même l'étape de
    déploiement (approbation, vérification de santé, retour arrière).
- **Risque** : mémoire. Plan B si Docker ne tenait pas : instance Oracle Ampere A1 (ARM).
  Mesure du 6 décembre 2026 : Docker tient (≈ 400 Mio disponibles avec le modèle chargé,
  contre ≈ 414 Mio sans Docker) ; le plan B n'est pas nécessaire. Détails dans
  [06-docker-prod.md](06-docker-prod.md).

## D2. Une seule image (application + modèle)

- **Contexte** : le schéma principal du cours place « MOD + APP » dans un même conteneur,
  promu de Docker Dev à Docker Prod. D'autres schémas montrent l'application (port 80) et
  un service du modèle (port 8080) dans deux conteneurs.
- **Options** : un conteneur ; deux conteneurs (application + service du modèle).
- **Décision** : un conteneur, une image promue de Dev à Prod.
- **Critères** : fidélité au schéma principal, simplicité, mémoire (un seul processus
  Python sur une VM de 1 Gio). L'application fonctionne déjà sans IA si le modèle est
  indisponible.

## D3. Stockage objet Oracle pour DVC et l'historique MLflow

- **Options** : DagsHub (*remote* DVC + serveur MLflow) ; Google Drive (cahier05) ; stockage
  objet Oracle (compatible S3) ; serveur MLflow sur la VM.
- **Choix initial** : DagsHub. **Abandonné** le 7 décembre 2026 : inscriptions fermées
  (« Registration is closed »).
- **Décision** : seau privé `pickfilm-chaine` du stockage objet Oracle pour le *remote* DVC
  et pour l'historique MLflow (fichiers des exécutions, artefacts) ; interface MLflow lancée
  à la demande sur le poste ([`chaine/mlflow/interface.sh`](../../chaine/mlflow/interface.sh)).
- **Critères** : inclus dans le niveau gratuit (20 Gio, 50 000 requêtes par mois), API S3
  utilisable depuis GitHub Actions avec une paire de clés, aucune charge sur la VM.
  L'authentification Google Drive depuis un runner est fragile, et un serveur MLflow
  permanent ne tient pas dans la mémoire restante de la VM.

## D4. Environnements : Docker Dev éphémère, Docker Prod avec approbation manuelle

- **Décision** : pas de pré-production permanente. Docker Dev est lancé dans le runner
  GitHub Actions pour les tests de fumée ; la production demande une approbation manuelle
  (environnement GitHub « production »).
- **Critères** : une pré-production permanente sur la VM doublerait la mémoire
  nécessaire ; le runner offre un environnement propre à chaque exécution.

## D5. Flux Git : branches, *pull requests* et `main` protégée

- **Décision** : plus de *push* direct sur `main`. La fusion exige une chaîne au vert.

## D6. Bouton *Actualizar* conservé en secours

- **Décision** : le déploiement par systemd reste disponible si le déploiement Docker
  échoue, le temps que la nouvelle chaîne fasse ses preuves.

## D7. Langue du code de la chaîne

- **Contexte** : le plan de cours exige des identifiants et des commentaires en français.
- **Décision** : le code nouveau de la chaîne est en français ; l'application existante
  garde ses conventions.

## D8. Valeur réelle (*y réel*) des recommandations

- **Contexte** : une recommandation n'a pas de valeur réelle observable (cas 3 vu en
  classe).
- **Décision** : jeu d'évaluation annoté par un expert du domaine (le développeur) pour
  l'évaluation ; en production, signal indirect (titre recommandé marqué « vu » ou ajouté
  à « Ma liste »).

## D9. Evidently hors du conteneur de production

- **Décision** : le rapport est produit par un workflow planifié de GitHub Actions à
  partir du journal des requêtes, pas dans l'application.
- **Critères** : Evidently et ses dépendances consomment beaucoup de mémoire ; la VM est
  déjà proche de sa limite.

## D10. GitHub Pages pour la documentation et les rapports

- **Décision** : publier la documentation, l'historique des métriques et les rapports
  Evidently.
- **Attention** : les rapports contiennent des requêtes réelles ; ils ne doivent contenir
  aucune donnée privée (identifiants, configuration).

## D11. Fin de l'essai gratuit Oracle : rester sur les ressources « Always Free »

- **Contexte** : l'essai gratuit du compte Oracle a expiré le 22 novembre 2026. Les
  ressources qui ne sont pas « Always Free » seront supprimées après le 21 décembre 2026.
- **Vérification** : la VM est de forme `VM.Standard.E2.1.Micro`, étiquetée *Always Free* ;
  le stockage objet reste gratuit jusqu'à 20 Gio. La chaîne n'est pas touchée.
- **Risque restant** : Oracle peut récupérer une instance *Always Free* inactive (sur 7 jours,
  95ᵉ centile du processeur et utilisation du réseau sous 20 %), ce qui est probable pour
  une application peu utilisée.
- **Mesures** : copie du catalogue téléchargée hors de la VM (bouton « Descargar copia
  SQLite » de l'administration, 61,4 Mo le 7 décembre 2026) ; l'image Docker publiée par la
  chaîne permet de redéployer sur une nouvelle VM en quelques minutes. Option à évaluer :
  passage au paiement à l'usage (ressources gratuites conservées, alerte budgétaire).

## D12. Docker Dev : catalogue d'essai et publication de l'image sur `main` seulement

- **Catalogue** : le vrai `catalog.db` contient des données privées du fournisseur IPTV.
  Docker Dev utilise un catalogue d'essai reconstruit à partir du catalogue figé (DVC,
  données publiques de TMDB) : les 300 films et 100 séries les plus votés. Il est indexé
  par l'image elle-même, ce qui vérifie le modèle de l'image.
- **Publication** : l'image est construite et testée sur toutes les branches, mais publiée
  dans GHCR seulement depuis `main` (après fusion d'une PR dont toutes les vérifications
  sont passées). Une seule construction par exécution : l'image publiée est celle qui a
  passé les tests de fumée.
- **Critères** : pas de données privées hors de la VM ; pas d'images de branches
  abandonnées dans le registre ; « construire une fois, déployer partout ».

## D13. Déploiement par SSH, avec une clé limitée au script de déploiement

- **Options** : *push* par SSH depuis GitHub Actions ; *pull* par la VM (minuteur systemd
  qui surveille une étiquette dans GHCR, modèle GitOps).
- **Décision** : *push* par SSH. Les journaux du déploiement s'affichent dans GitHub
  Actions et la chaîne reste lisible de bout en bout.
- **Risques et mesures** : le port 22 est ouvert à Internet (les adresses des runners
  changent) et une clé de la VM est dans GitHub. La clé est dédiée et limitée dans
  `authorized_keys` (`command="…/deployer.sh",restrict`) : elle ne peut lancer que
  `deployer <sha>` ou `etat`. Elle est un secret de l'environnement `production`, remis au
  runner seulement après l'approbation. L'empreinte de la VM est fixée d'avance. Le script
  est installé à la main sur la VM : le dépôt ne peut pas le modifier.

## D14. Suivi : export par SSH en lecture seule, aucune requête brute publiée

- **Options** : export par SSH avec une deuxième clé limitée ; envoi du journal par la VM
  vers le stockage objet Oracle.
- **Décision** : SSH, avec une clé limitée à `exporter_journal.sh` (lecture seule, base
  ouverte en `mode=ro`), secret de l'environnement `suivi` (branche `main`, sans
  approbation pour que le workflow planifié tourne seul).
- **Critères** : aucune clé du stockage objet sur la VM (elles donnent accès à tout le seau,
  DVC et MLflow compris) ; mécanisme déjà éprouvé au déploiement.
- **Confidentialité** : le journal contient le texte des requêtes. Il n'est ni affiché, ni
  conservé, ni publié comme artefact ; GitHub Pages ne reçoit que des caractéristiques et
  des indicateurs agrégés.

