from pathlib import Path

from gpubot.config import load_watchlist
from gpubot.models import Offer
from gpubot.pricing import finalize

ROOT = Path(__file__).resolve().parent.parent
WL = load_watchlist(ROOT / "watchlist.yml")

TS = "2026-12-01T06:00:00Z"


def mk(shop, slot, price, model_id=None, shipping=0.0, title=None, params=None, **kw):
    o = Offer(shop=shop, slot=slot, title=title or f"{slot} {model_id or ''} {price}", url=kw.pop("url", f"https://{shop}.pl/{slot}/{model_id}/{price}"),
              price_list=price, model_id=model_id, shipping=shipping, params=params or {}, ts=kw.pop("ts", TS), **kw)
    return finalize(o, today="2026-12-01")


# Pełny, zgodny komplet części dla sklepu (ceny bazowe, można podbić mnożnikiem)
def catalog(shop, gpu="rx-9070", cpu="r5-9600x", mult=1.0, shipping=0.0, psu_watts=750):
    def p(x):
        return round(x * mult, 2)
    return [
        mk(shop, "gpu", p(2400), gpu, shipping),
        mk(shop, "cpu", p(850), cpu, shipping),
        mk(shop, "mb", p(600), None, shipping, params={"socket": "AM5", "memory": "DDR5", "chipset": "B650"}),
        mk(shop, "ram", p(500), None, shipping, params={"type": "DDR5", "cl": 30, "total_gb": 32, "modules": 2}),
        mk(shop, "ssd", p(350), None, shipping, params={"gen": 4, "read_mbs": 7000}),
        mk(shop, "psu", p(450), None, shipping, params={"watts": psu_watts, "atx": "3.1"}),
        mk(shop, "cooler", p(150), None, shipping, params={"am5": True, "tdp_w": 220}),
        mk(shop, "case", p(300), None, shipping, params={"gpu_len_mm": 400, "fans": 3}),
    ]
