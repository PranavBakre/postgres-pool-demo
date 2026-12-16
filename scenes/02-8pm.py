import sys
from demo import run_load

for variant in sys.argv[1:] or ["constant", "ramp"]:
    if variant not in ("constant", "ramp"):
        raise ValueError(variant)
    run_load(500, hold=True, variant=variant, ramp=variant == "ramp", full_arrivals=True)
