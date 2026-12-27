# Mémoire détaillée du terminal

Complète `CLAUDE.md`. Ici : ce qui a été décidé, mesuré, essayé puis écarté, et les pièges déjà rencontrés. Tout est daté de la V76 (26 décembre 2026) ; si le code dit autre chose, c'est le code qui a raison, et cette page se corrige.

## Les versions récentes, une ligne chacune

| Version | Ce qu'elle a apporté | Où regarder |
|---|---|---|
| V76 | Page « Mes trades » : une adresse Hyperliquid à coller, bilan, commentaire par trade, conseils | `engine/compte.py`, `engine/bilan.py`, `engine/conseils.py`, `ingest/compte.py`, `web/trades.js` |
| V75 | Seulement l'actualité vérifiée, lue en 16 s environ au lieu de 58 | `engine/verite.py`, `engine/nouvelles.py`, `ingest/actu.py`, `alerts/newsalert.py`, `web/fil.js` |
| V74 | Actualité en direct ; ETH, ZEC, HYPE ; zones de squeeze notées chaque heure et jugées après coup | `ingest/actu.py`, `data/zones.py`, `engine/preuve.py`, `data/packs/` |
| V73 | Vraies positions ouvertes sur Hyperliquid : entrées, coincés, liquidations, stops | `ingest/hyper.py`, `engine/coinces.py`, `web/qtab.js` |
| V72 | Idées de 3 jours à 2 semaines, rattrapage terminal fermé, carnet et murs, « Qui est piégé ? », VWAP à étoiles | `engine/swing.py`, `ingest/radar.py`, `alerts/ideas.py`, `alerts/ideacard.py`, `engine/piege.py`, `data/murs.py`, `engine/vwapx.py` |
| V71 | Flux d'options lu échange par échange, page Options, gamma mesuré | `ingest/optflow.py`, `quant/optlab.py`, `engine/optview.py`, `web/options.js` |
| V70 | Bitcoin depuis juillet 2010 dans un fichier compact, contrôle permanent des données, mémoire divisée par presque trois | `data/longhist.py`, `data/checkup.py` |
| V69 | Interface redessinée, outils de dessin, bilans macro en image | `web/viz.js`, `web/desk.js`, `web/dessins.js`, `web/rail.js` |
| V68 | Le journal suit la règle mesurée, Telegram ne perd rien, la mise à jour ne recule jamais | `alerts/trades.py`, `updater.py` |

Les pages se rejoignent par l'adresse : `#/desk`, `#/quant`, `#/options`, `#/macro` (actualité : `#/macro/news`), `#/ideas`, `#/trades`, `#/backtest`.

## La règle des idées de trade (ne pas y toucher sans remesurer)

- Toutes les 4 heures, 31 cryptos sont lues. Deux situations : **acheteurs piégés** (vente) et **cassure portée** (achat).
- Il faut une **vague** : 5 cryptos différentes dans la même situation en 72 heures. BTC, SOL et ETH peuvent alors être pris ; PUMP et ZEC seulement s'ils donnent le signal eux-mêmes ; **aucune idée sur HYPE**, la règle y perd (42 gagnants sur 100, 13 trades).
- Plan : stop à 1,5 fois l'amplitude quotidienne, moitié sortie à 1 fois le risque puis stop à l'entrée, reste à 2 fois, 14 jours au plus.
- Pas d'idée contre un choc : prix parti d'au moins 1,5 fois l'amplitude quotidienne dans l'autre sens en 24 heures (`SHOCK`).
- **Mesure sans tricher (2023 à 2026, frais et funding compris)** : 58 gagnants sur 100, +0,17 fois le risque par trade, 145 trades. Au hasard : 49 sur 100, −0,03. Les achats font nettement mieux que les ventes, sur peu de cas.
- La version « flattée » (69 sur 100, V72) connaissait déjà ces années : ne la cite jamais seule.
- **Il n'y a plus d'année vierge** : 2022 à 2026 ont toutes été regardées. Toute nouvelle règle se juge en marche avant (apprise sur le passé seulement), et on le dit.
- Refaire la mesure : `tools/mesure_swing.py`, résultat dans `reports/swing_ALL.json`.

## Déjà essayé, et ce que ça a donné

| Idée | Résultat | Décision |
|---|---|---|
| Première version de la règle, figée puis essayée sur 2026 | 45 gagnants sur 100, −0,09 ; avant 2026 elle affichait 66 | Abandonnée, règle refaite en marche avant |
| Vendeurs piégés (achat) | 53 sur 100, +0,06 | Écartée |
| Repli sur le VWAP | 57 sur 100, +0,14, pas assez net | Écartée |
| Flux des ETF pour filtrer les idées | 61 sur 100 dans le sens du flux, 64 contre (104 trades) | Montré, ne compte pas |
| « Qui est piégé ? » comme signal | Effet réel mais trop faible (−0,85 % en 7 jours après des acheteurs piégés) | Montré comme un vent, pas un signal |
| Rebond sur un VWAP | Repoussé 48 à 49 fois sur 100, comme une ligne décalée au hasard | Un VWAP n'est ni un sol ni un plafond. Le **côté** du prix, lui, compte un peu : d'où les étoiles |
| Anciens niveaux de volume (POC, zone de valeur) | Retouchés aussi souvent qu'un prix symétrique | Ni aimant ni mur |
| Murs du carnet | 17 tenus sur 32 touchés, trois jours de 2024 | Montre où est l'argent, pas un rebond |
| Absorptions à la minute | 3 sur 4 traversées aussitôt | Retirées ; une seule marque par endroit, sans promesse |
| Idées en 4 heures et 1 heure (ancienne règle « divergence ») | Pas validées | Plus envoyées |
| Discussion avec Claude et avis sur X dans le terminal | L'utilisateur n'en voulait plus | Retirés en V72, ne pas les remettre |

Montants « positions menacées » : avant la V72 ils étaient 6 à 15 fois trop élevés. Ils sont maintenant calés sur les vraies liquidations de Binance (`MAP_REAL`).

## Hyperliquid

- Limite de la bourse : 1 200 points par minute et par adresse IP. `ingest/hyper.py` (toutes les positions) en prend 800, `ingest/compte.py` (« Mes trades ») 240, plus 60 pour un clic. Pendant la première lecture d'une adresse, le premier **prête** son débit au second : le total ne change pas. Ne monte pas ces chiffres sans refaire le compte.
- Bougies : les 5 000 dernières par unité de temps seulement. Un vieux trade court n'a donc plus de trajet.
- Le comptant est à part : un transfert de jetons fausse le prix d'achat gardé par la bourse.
- L'intérêt ouvert publié additionne acheteurs et vendeurs : compare chaque côté à la moitié.
- **Mes trades, vérifié** : 88 comptes publics, 10 296 trades, somme juste au centime ; sur 12 comptes, 8 à moins de 1 % du total de la bourse, 2 entre 1 et 3 %, 2 avec un écart plus grand et inexpliqué (la page l'affiche).
- **Conseils, mesurés** : sur 40 comptes publics qui en ont reçu, ils ont encore aidé ensuite 64 % du temps. Un conseil doit avoir aidé dans les deux moitiés de l'historique, sur 8 trades au moins ; rien sous 20 trades.
- Aucune adresse réelle dans le dépôt ni sur une image : le compte inventé de `tests/fakecompte.py` sert à ça.

## Actualité

- Une nouvelle s'affiche si elle est officielle, recoupée par deux sources indépendantes dont une rédaction reconnue, ou tenue par la durée (deux heures sans démenti). Un sujet sensible attend une heure de plus. Le reste n'est **jamais** montré, seulement compté.
- Deux nouvelles ne se confirment que si elles racontent le même fait : une rétrospective, un nom de rubrique ou un chiffre différent ne prouvent rien. Trois fausses confirmations de ce genre ont été trouvées en relisant de vraies nouvelles « vérifiées » : relis-en toujours après avoir touché à `engine/verite.py` ou `engine/nouvelles.py`.
- Le prix à payer : environ 2 h 35 entre le premier article et la preuve (valeur du milieu).
- Si un site refuse les robots, on ne le contourne pas.

## Mise à jour automatique

- `updater.py` regarde toutes les branches et choisit la version la plus haute ; à égalité, le commit le plus récent. Il ne descend jamais. Il copie `terminal/` seulement, vérifie que le code se compile, garde une sauvegarde, et `run.py` la remet si la nouvelle version plante au démarrage.
- Un fichier retiré du dépôt est retiré du PC. Jamais touchés : `data_local`, `.env`, `.update`, `.git`.
- Après un changement de fichiers de l'extérieur, le terminal redémarre tout seul une trentaine de secondes plus tard.
- Sans jeton, GitHub accepte 60 demandes par heure.

## Pièges déjà rencontrés

- **Un lecteur jamais démarré** : l'actualité de la V74 passait tous ses tests, mais rien ne la lançait dans un vrai démarrage. Seule la répétition de la mise à jour l'a montré.
- **Un banc d'essai trop gentil ou trop dur** : l'ancien chiffre « 71 s vers 13 s » à l'ouverture venait en partie d'un faux Coinbase qui ne répondait pas. Compare deux versions sur le même dossier, avec les mêmes réponses.
- Les premières réponses après l'ouverture sont lentes (gros calculs) : ce n'est pas une panne.
- `run.py` lance un second processus (`--child`) : arrête les deux, sinon l'ancien garde le port.
- Les archives `metrics` de Binance ne sont pas toujours dans l'ordre des heures : prends la vraie dernière lecture.
- Funding : ramène tout à 8 heures avant de comparer (PUMP ne paie pas au même rythme).
- Un gros ordre arrive en plusieurs lignes : regroupe-les avant de compter.
- JavaScript : jamais de commentaire `//` avant du code sur la même ligne ; `classList.contains` dans les tests.
- Certains vieux tests cherchent des morceaux de code mot pour mot (`tests/test_v29.py`, `test_v43.py`, `test_v46.py`, `test_v53.py`, `test_v57.py`, `test_v58.py`) : change-les en connaissance de cause.
- Depuis un conteneur Claude, Binance, Deribit, Telegram et d'autres sont souvent bloqués : les tests passent par de faux serveurs (`tests/fake*.py`). Dis-le toujours à l'utilisateur quand un branchement n'a pas été essayé en vrai.

## Pas encore vérifié en vrai

- Sur le PC de l'utilisateur : les options (Deribit et l'ETF de BlackRock), le message Telegram de démarrage, le troisième signe de squeeze (Binance). Questions posées, sans réponse pour l'instant.
- « Mes trades » avec sa vraie adresse : premier essai attendu. Regarder d'abord la mention à droite de « Résultat cumulé » (total vérifié, ou écart affiché).
- « Est-ce que ça marche ? » (zones de squeeze) : il faut au moins 20 jours de carnet, donc rien à conclure avant la mi-janvier 2027.

## Pistes

- **Faire tourner le terminal 24 h/24** sur un petit serveur (`terminal/serveur/GUIDE.md`) : c'est ce qui apporterait le plus, car l'actualité, le carnet et les zones ne vivent que terminal ouvert. Proposé, pas encore choisi.
- Un résumé Telegram à chaque trade fermé de « Mes trades ». Pas demandé, à proposer.

## Tenir cette mémoire à jour

À chaque version : une ligne dans le tableau du haut, ce qui a été essayé et écarté avec ses chiffres, les nouveaux pièges, ce qui reste à vérifier. Court et exact. Pas de journal de séance, rien de personnel.
