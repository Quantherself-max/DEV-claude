"""Le terminal en données fabriquées, avec un compte Hyperliquid inventé : python3 atelier/demo.py <port> [vide]
« vide » : aucune adresse suivie, pour voir la page « Mes trades » avant de coller une adresse. Ctrl+C pour arrêter."""
from __future__ import annotations
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

os.environ.setdefault("LIQ_TEST_DOUBLES", "1")
ROOT = Path(__file__).resolve().parent.parent / "terminal"
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
import fakecompte as fc
import ingest.compte as ic
import server
from config import Config

H = 3600000
now = int(time.time() * 1000)
market = fc.Market(now)
account = fc.habits(market)
p, t = market.px("ETH", now), now - 40 * H                                # deux positions encore ouvertes : une en gain avec un stop, une en perte sans stop
up = p > market.px("ETH", t)
account.trade("ETH", 1 if up else -1, t, None, 3000, stop=p * (.95 if up else 1.05), goal=p * (1.07 if up else .93))
coin, t = next(c for c in ("SOL", "HYPE", "BTC") if not account.pos.get(c, (0, 0))[0]), now - 47 * H
account.trade(coin, 1 if market.px(coin, now) < market.px(coin, t) else -1, t, None, 1500)
fake = fc.Server(account)
ic.BUDGET = ic.CLICK = 60000                                              # le faux serveur n'a pas de limite : tout arrive en quelques secondes
port = int(sys.argv[1]) if len(sys.argv) > 1 else 8871
app = server.App(Config(source="simulated", symbols=("BTCUSDT", "SOLUSDT", "ETHUSDT"), data_dir=tempfile.mkdtemp(), port=port, hyper_base=fake.base, hyper_on=False),
                 env_path=Path(tempfile.mkdtemp()) / ".env")
threading.Thread(target=server.serve(app).serve_forever, daemon=True).start()
app.start_background()
threading.Thread(target=app.refresh_loop, daemon=True).start()
if "vide" not in sys.argv[2:]:
    app.wallet.follow(fc.ME)
print(f"prêt : http://127.0.0.1:{port}", flush=True)
threading.Event().wait()
