import sys
from demo import run_load

for rate in map(int, sys.argv[1:] or [500, 5000]):
    run_load(rate, copies=10, proxy=True, variant=str(rate))
