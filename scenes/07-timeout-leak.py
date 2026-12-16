import json
from demo import call, root, save, save_database_log, sql, start

start(proxy=True)
data = {}
for mode in ["leak", "local", "role"]:
    if mode == "role":
        sql("ALTER ROLE app SET statement_timeout = '2s'")
    sql("RECONNECT postgres", True)
    sql("WAIT_CLOSE postgres", True)
    output = call("exec", "-T", "app", "node", "src/timeout.mjs", mode)
    (root / f"{mode}.txt").write_text(output + "\n")
    data[mode] = json.loads(output)
save(root / "summary.json", data)
save_database_log()
