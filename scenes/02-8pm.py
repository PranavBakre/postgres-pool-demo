import sys
from demo import run_load

for variant in sys.argv[1:] or ["constant", "ramp"]:
    if variant not in ("constant", "ramp", "constant-capped", "ramp-capped"):
        raise ValueError(variant)
    run_load(500, hold=True, variant=variant, ramp=variant.startswith("ramp"),
             full_arrivals=not variant.endswith("-capped"))
