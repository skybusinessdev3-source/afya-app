AFYA — PATCH AUDIT CONVERSION USD / FC

Fichiers modifiés :
- apps/finance/models.py
- apps/finance/views.py
- apps/finance/tests.py
- apps/medicine/models.py
- apps/laboratory/models.py
- apps/pharmacy/views.py
- templates/settings_app/index.html

Installation locale :
1. Faire une copie de sauvegarde du projet local.
2. Remplacer les fichiers correspondants par ceux du patch.
3. Depuis le dossier du projet, activer l'environnement virtuel.
4. Exécuter : python manage.py check
5. Exécuter : python manage.py test apps.finance
6. Tester manuellement une facture USD, une facture FC, un paiement mixte,
   une correction de montant, une tentative de changement de devise et une vente pharmacie.

IMPORTANT :
- Ne pas pousser en production avant validation de tous les tests.
- Les tests Django n'ont pas pu être exécutés dans l'environnement de préparation :
  Django n'y est pas installé et l'archive source ne contient pas requirements.txt.
- La compilation Python et la vérification syntaxique JavaScript ont réussi.
- Ce patch ne contient ni .env, ni base de données, ni médias, ni environnement virtuel.
