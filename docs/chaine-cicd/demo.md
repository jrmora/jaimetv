# Scénario de démonstration

> Statut : à préparer à l'étape 7, quand la chaîne sera complète.

Objectif : montrer en direct que la chaîne **détecte une régression** du modèle et
l'empêche d'atteindre la production, puis qu'une version correcte va jusqu'au bout.

1. **Régression bloquée** : une *pull request* dégrade volontairement les poids du
   recommandeur. Les tests unitaires passent, mais l'évaluation (④) fait baisser les
   métriques sous la référence : la barrière de qualité échoue et la fusion est bloquée.
   Le rapport CML de la PR montre les métriques avant et après.
2. **Correction** : un nouveau commit rétablit les poids. La chaîne repasse au vert ;
   l'exécution MLflow apparaît à côté de la précédente.
3. **Mise en production** : fusion dans `main`, image construite, Docker Dev au vert,
   approbation manuelle, déploiement sur Oracle et vérification de santé.
4. **Suivi** : ouverture du dernier rapport Evidently sur GitHub Pages et lecture de la
   dérive entre les requêtes de référence et les requêtes réelles.

À préparer : branche de démonstration, captures de secours au cas où le réseau de la
salle poserait problème.
