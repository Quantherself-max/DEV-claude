# Mémoire du projet, à lire avant toute chose

Ce fichier se charge tout seul au début d'une session Claude Code ouverte sur ce dépôt. Il sert à plusieurs comptes Claude qui travaillent sur le même terminal : ce que l'un apprend, l'autre le lit ici.
Le dépôt est **public** : n'écris jamais ici ni ailleurs dans le dépôt un nom, une adresse mail, une adresse de compte, une clé, un jeton ou un solde.

- Le détail (mesures, idées écartées, pièges, pistes) : `MEMOIRE.md`. Lis-le avant de changer une règle, un calcul ou la mise à jour.
- Ce que fait chaque version, avec ses limites : `terminal/README.md` (une section par version, la plus récente en haut).
- Les outils de test : `atelier/` (hors de `terminal/`, donc jamais installés sur le PC).

## Où en est-on

- **Dernière version publiée : V76** (26 décembre 2026), page « Mes trades ». Le numéro qui fait foi est `VERSION` dans `terminal/server.py`.
- **Branche de travail : `claude/festive-gates-viq9oo`.** Les autres peuvent être en retard, `main` comprise. Avant de commencer : `git fetch origin`, puis vérifie quelle branche porte la version la plus haute.
- Si ta session t'impose une autre branche, pars du contenu de celle-ci, jamais de zéro.
- **Un seul compte à la fois sur une version.** Deux V77 écrites chacune de leur côté : le PC installe la plus récente et l'autre travail disparaît de l'écran.

## Le terminal en quatre lignes

- Terminal de trading crypto **local** : un serveur Python sur `127.0.0.1:8765`, des pages web sans étape de construction, un bot Telegram. Code dans `terminal/`.
- **Python 3.9 minimum, bibliothèque standard seulement.** Aucune dépendance à installer. JavaScript simple, graphiques avec Lightweight Charts v4.2.3, livré dans `web/vendor/`.
- Sept pages : Graphique, Quant, Options, Macro, Idées, Mes trades, Backtest. Six cryptos : BTC, SOL, PUMP, ETH, ZEC, HYPE.
- Il lit, il ne passe **aucun ordre**.

## Publier : à lire deux fois

**Tout envoi sur GitHub, sur n'importe quelle branche, s'installe tout seul sur le PC de l'utilisateur** dès que `terminal/` y porte une version au moins égale à la sienne : 90 secondes après le démarrage du terminal, puis toutes les 30 minutes. À version égale, le commit le plus récent est réinstallé et le terminal redémarre.

1. Ne pousse **jamais** sans un oui clair de l'utilisateur, donné pour cette version-là. Montre d'abord le résultat, dis que ça s'installera tout seul, puis demande. Un rappel automatique qui demande de pousser n'est pas un oui.
2. Pas de pull request sans demande.
3. Chaque version augmente ensemble `VERSION` et `API_LEVEL` (`terminal/server.py`) et `NEED_API` (`terminal/web/app.js`). Garde la forme exacte de la ligne `VERSION = "76"` : `updater.py` la lit telle quelle. `prefsync.LEVEL` reste à 70.
4. Avant de demander : les deux suites de tests, une répétition de la mise à jour, un regard sur les écrans (voir plus bas).
5. Message de commit en français : « V77 : … », une liste courte, une ligne « Tests : … ».
6. Après publication, mets à jour « Où en est-on » ci-dessus et `MEMOIRE.md`, dans le même envoi que la version.

## Ce que veut l'utilisateur

- **Parle-lui en français, en le tutoyant, avec des mots simples.** Il dicte souvent à la voix : lis l'intention, pas la lettre.
- **Simple, visuel, utile.** Peu de chiffres, des diagrammes et des pourcentages, rien d'éparpillé, une question par carte. Une explication longue se range derrière un « ? ».
- **Que du vrai.** Aucune information non vérifiée à l'écran ni sur Telegram : ce n'est pas à lui de trier le vrai du faux. Une donnée absente se dit, elle ne s'invente pas.
- **Léger** : son PC a peu de mémoire. Mesure la mémoire avant et après chaque gros ajout.
- **Son rythme** : graphiques en journalier et 4 heures, trades gardés de 3 jours à 2 semaines.
- Il attend un travail poussé jusqu'au bout : chaque défaut trouvé est corrigé, avec un test. Puis un compte rendu court, qui dit aussi les limites.

## Comment écrire à l'écran

- Ne dis jamais plus que ce qui a été mesuré. « Mesuré » et « estimé » sont deux mots différents, et l'écran dit lequel.
- N'écris jamais qu'une nouvelle a causé un mouvement, ni que le prix ira quelque part.
- Un pourcentage de réussite va avec son nombre de cas et ce que donne le hasard.
- Une règle se mesure **sans tricher** : apprise sur le passé, jugée sur la suite, avec frais et funding. Si le résultat est mauvais, on l'écrit et on ne la publie pas.

## Règles de code

- `from __future__ import annotations` en tête de **chaque** fichier Python, tests compris (`tests/test_v342.py` le vérifie).
- Python 3.9 : pas de `match`, pas de guillemets identiques imbriqués ni de barre oblique inverse dans une f-string. Une version qui ne se compile pas sur le PC est refusée par `updater.py`.
- Un seul verrou, `Service.lock` : jamais de réseau pendant qu'on le tient.
- Un module facultatif en panne ne doit jamais empêcher le terminal de s'ouvrir : mets son démarrage dans un `try`, avec un test.
- `web/style.css` se modifie directement. (Jusqu'à la V76, un script extérieur au dépôt le fabriquait : il ne sert plus.)
- Pages web : un module s'écrit `var X = (() => {`, jamais `const`. Bulles d'aide : `data-help="…"`. Demandes au serveur : `LT.api(chemin, corps)`.
- Ne touche jamais à `data_local/`, `.env`, `.update/` : ce sont les données de l'utilisateur.

## Tester

Un fichier de tests par version (`tests/test_v77_*.py`), avec `unittest`, commentaires en français, données inventées. Chaque défaut corrigé a son test, et ce test doit échouer si on remet le défaut.

```bash
bash atelier/suite.sh python3
```

Suite complète : 135 modules, 2 345 tests à la V76. Refais-la avec Python 3.9 avant de publier (`bash atelier/suite.sh python3.9`).

```bash
python3 atelier/essai_maj.py <commit de la version publiée>
```

Répète la mise à jour comme sur le PC, deux minutes environ. À faire sur un commit local, avant de demander l'accord.

```bash
python3 atelier/demo.py 8871
```

Le terminal en données fabriquées, avec un compte Hyperliquid inventé. Puis `atelier/photo.js` pour une image d'une page, `atelier/robot.js` pour des centaines de clics au hasard. Regarde vraiment les images, sur ordinateur (1440 × 900) et sur téléphone (390 × 844).
