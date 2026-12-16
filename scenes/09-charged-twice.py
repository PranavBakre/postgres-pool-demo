import json
from demo import call, root, save, sql, start

ttl = 2000
start(ttl=ttl)
with (root / "app.txt").open("w") as log:
    charges = json.loads(call("exec", "-T", "app", "node", "src/retry.mjs", stderr=log))
(root / "gateway.txt").write_text(call("logs", "--no-color", "payments") + "\n")
(root / "orders.txt").write_text(sql("TABLE checkout") + "\n")
counts = {key: len(items) for key, items in charges.items()}
save(root / "summary.json", dict(ttl_ms=ttl, counts=counts, charges=charges))
