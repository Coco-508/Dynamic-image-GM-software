# Logiciel MJ

Application de bureau Windows (Python 3.13, PySide6, SQLite, Pillow) pour gérer une campagne de JDR, générer des illustrations avec Gemini et les afficher aux joueurs sur un second écran.
Cahier des charges : `Document sans titre.txt`. **État : V5**, dernière version prévue (campagnes, fiches et liens, génération et variantes, dictée, écran des joueurs, historique). La carte interactive a été écartée par le MJ. Non faits : mise en forme et images dans le texte des fiches, sauvegardes, diaporama.

## Commandes (PowerShell, depuis la racine)

```powershell
# Installation (python n'est pas forcément dans le PATH)
& "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe" -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-dev.txt

# Lancer l'application
.\.venv\Scripts\python -m logiciel_mj

# Tous les tests, puis un seul
.\.venv\Scripts\python -m pytest
.\.venv\Scripts\python -m pytest tests/test_core.py -k search
```

Pas de compilation ni d'exécutable pour l'instant. Les données vont dans `Documents\Logiciel_JDR` ; pour un essai, définir `$env:LOGICIEL_MJ_DATA` vers un dossier jetable afin de ne pas toucher aux vraies campagnes.

## Organisation

- `logiciel_mj/core/` : données et règles métier, **sans aucun import PySide6**.
  - `database.py` : schéma et migrations ; `campaign.py` : toutes les opérations sur une campagne ; `library.py` : liste des campagnes et `settings.json`.
  - `scene.py` : scène → texte et images de la requête ; `gemini.py` : client HTTP (API Interactions) ; `credentials.py` : clé API dans Windows ; `history.py` : classement par session ou par jour ; `recorder.py` : micro.
- `logiciel_mj/ui/` : widgets, **sans SQL** ; tout passe par `Campaign`. Onglets : `campaign_tab.py`, `illustration_tab.py` et `history_tab.py` ; écran des joueurs : `player_display.py` ; dictée : `dictation.py` ; images des fiches : `entry_image_dialog.py` (générer), `entry_image_picker.py` (choisir).
- `tests/` : `test_core.py`, `test_generation.py` (faux serveur Gemini local), `test_ui.py`, `test_illustration_tab.py`, `test_history.py`, `test_v5.py` (liens, variantes, dictée), `test_entry_images.py` (images des fiches, galerie « Autres ») et `test_player_display.py` (Qt en mode `offscreen`, deux écrans simulés par `screens.json`).

Une campagne est un dossier autonome, `Campaigns/<nom>/`, contenant `campaign.db`, `Images/` (fiches) et `Illustrations/` (générées).

## Conventions

- Code en anglais ; textes affichés, commentaires et docstrings en français.
- Schéma : ajouter une migration à la fin de `MIGRATIONS`, ne jamais modifier une migration existante.
- Erreur destinée au MJ : lever `CampaignError` avec un message en français. `show_error` (`__main__.py`) l'affiche ; ne pas ajouter de boîte de dialogue à chaque appel.
- Images : fichiers sur le disque, seul le nom est en base. Conserver l'original intact (il servira de référence à Gemini) et afficher via `ui/pixmaps.thumbnail`.
- Qt avale les exceptions des slots ; `slot_errors` (`conftest.py`) les transforme en échecs de test. Mettre l'état à jour avant d'émettre un signal ou d'ouvrir une fenêtre.
- Une fiche qui a des images a exactement une image de référence.
- Les deux onglets partagent les mêmes données. Retrouver personnages et lieux par `category.role`, jamais par le nom, que le MJ peut changer.
- Fiches enregistrées automatiquement : appeler `EntryPanel.flush()` avant de changer de fiche ou de fermer une campagne.
- Clé API : uniquement via `credentials.py` ; jamais dans un fichier, un journal ou un message d'erreur.
- Micro : actif seulement entre deux clics du MJ, jamais dans les tests ; `Recorder` s'utilise depuis un seul fil et doit être fermé avec la campagne.
- Seuls le titre et `entry.appearance` d'une fiche vont à Gemini ; jamais `body` ni les tags, qui peuvent contenir des secrets du MJ. Seule exception : dans `EntryImageDialog`, le MJ peut ajouter `body` d'un clic au texte qu'il relit avant l'envoi (la catégorie est aussi envoyée). Galerie « Autres » d'Illustrations (fiches hors personnages et lieux, une case par image) : titre et image seulement.
- Supprimer une campagne ou une illustration passe par la Corbeille (`ui/trash.py`), jamais par un effacement direct.
- Chaque génération est facturée : aucun appel ni nouvel essai automatique (« Régénérer » ne fait que préparer la scène), et les tests ne contactent jamais le vrai Gemini (`isolated_api` dans `conftest.py`).
- Les appels réseau passent par `BackgroundCall` ; la fonction confiée ne touche ni à SQLite ni aux widgets ; l'enregistrement se fait dans le fil de l'interface.
- Modèles, tailles et limites Gemini changent souvent : vérifier https://aistudio.google.com/docs/image-generation avant de modifier `gemini.py`.
- « Générer » et « Afficher » restent deux actions distinctes : rien n'apparaît sur l'écran des joueurs sans un clic du MJ, et `PlayerWindow` n'affiche que l'image (aucun texte, dialogue ou message d'erreur).
