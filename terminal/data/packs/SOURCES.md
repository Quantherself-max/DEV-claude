# Historique livré avec le terminal : sources et licences

Ces fichiers (`BTCUSDT.pack`, `SOLUSDT.pack`, `PUMPUSDT.pack`, et depuis la V74 `ETHUSDT.pack`, `ZECUSDT.pack`, `HYPEUSDT.pack`) sont fabriqués par `tools/build_history_pack.py` et lus par `data/longhist.py`.
Ils contiennent, par jour : la bougie, le volume échangé, et la répartition du volume selon le prix (pas de 0,03 %).
`recent.pack` (`tools/build_recent_pack.py`, lu par `data/recentpack.py`) contient les relevés récents tirés des archives officielles de Binance :
volume par taille d'ordre heure par heure (90 jours, perpétuel et comptant) et intérêt ouvert (toutes les 5 minutes sur 180 jours, une valeur par
heure depuis décembre 2021), sans aucun arrondi.

| Période (bitcoin) | Source | Origine | Licence |
|---|---|---|---|
| 17 juillet 2010 → 30 avril 2013 | Mt. Gox, chaque transaction | bitcoincharts.com, copie de l'Internet Archive, publiée par [randypng/mtgox-history](https://github.com/randypng/mtgox-history) | données publiques, source citée |
| 1er mai 2013 → 31 décembre 2019 | Bitstamp BTC/USD, bougies d'une minute | « Bitcoin Historical Data », Zielak (mczielinski), Kaggle, repris par [ff137/bitstamp-btcusd-minute-data](https://github.com/ff137/bitstamp-btcusd-minute-data) | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.fr) |
| depuis le 1er janvier 2020 | Binance, contrat perpétuel BTCUSDT, bougies d'une minute | archives officielles data.binance.vision (sommes de contrôle vérifiées) | données publiques de Binance |

SOLUSDT (depuis le 14 septembre 2020), PUMPUSDT (depuis le 10 juillet 2025), ETHUSDT (depuis le 1er janvier 2020), ZECUSDT (depuis le 5 février 2020) et
HYPEUSDT (depuis le 30 mai 2025) : archives officielles de Binance seulement.

Du 24 septembre au 22 décembre 2026 (24 décembre pour ETH, ZEC et HYPE), le volume à chaque prix vient de CHAQUE transaction (archives aggTrades), sauf le 27 octobre : ce jour-là,
l'archive des transactions de Binance n'a rien entre 00 h 02 et 00 h 30 UTC environ (1,1 à 1,5 % du volume de la journée, sur les six paires) ; la
journée garde donc la répartition de ses bougies d'une minute, qui, elles, sont complètes.

La partie Bitstamp étant sous licence CC BY-SA 4.0, le fichier `BTCUSDT.pack`, qui en est une adaptation (bougies regroupées par heure et par
jour, volume réparti par prix), est distribué sous la même licence.

Contrôles faits à la fabrication :
- Binance : prix d'ouverture, plus haut, plus bas et clôture identiques aux bougies d'un jour officielles sur toutes les journées comparées
  (2 548 pour le bitcoin, 2 286 pour SOL, 531 pour PUMP) ;
- Bitstamp : bougies identiques à celles refaites avec les transactions de bitcoincharts sur 1 981 420 minutes communes ;
- raccord Mt. Gox / Bitstamp le 1er mai 2013 : écart de prix de 0,01 % ;
- profils de volume faits avec les bougies d'une minute : sur novembre 2026, POC, VAH et VAL du mois identiques à ceux calculés avec chaque
  transaction ; sur une journée, POC à une ligne près (sur 100) dans 87 % des cas ;
- profils de volume faits avec chaque transaction, une fois rangés dans ce format : POC du jour identique 62 jours sur 62, pour les trois paires.
