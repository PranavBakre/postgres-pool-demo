import csv
import json
from pathlib import Path


def render(out, title=None):
    data = json.loads((out / "summary.json").read_text())
    with (out / "timeline.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    title = title or (out.name if out.parent.name == "results" else out.parent.name)
    rate = ("100 to " if data["ramp"] else "") + str(data["rate"])
    seconds = data["seconds"]
    span = max(len(rows), seconds)
    high = max(float(r["p99_ms"]) for r in rows if r["successes"] != "0")
    top = max(4, 4 * int(high / 4 + 1))
    svg = []
    if span > seconds + 1:
        svg.append(f'<rect x="{seconds/span*100}%" width="100%" height="100%" fill="var(--drain)"/>')
    for i in range(5):
        svg.append(f'<line x2="100%" y1="{25*i}%" y2="{25*i}%" stroke="var(--rule)"/>')
    for series in ("p99", "p50"):
        path = []
        command = "M"
        for row in rows:
            value = row[series+"_ms"]
            if value:
                x = (int(row["second"])+.5)/span*1000
                y = 400*(1-float(value)/top)
                path.append(f"{command}{x:.2f},{y:.2f}")
                command = "L"
            else:
                command = "M"
        svg.append(f'<path d="{" ".join(path)}" stroke="var(--{series})" '
                   'fill="none" stroke-width="3" vector-effect="non-scaling-stroke"/>')
    labels = "".join(f"<span>{top*i//4:,}</span>" for i in range(4, -1, -1))
    ticks = "".join(f"<span>{round(i*span/4, 1):g}</span>" for i in range(5))
    note = f" Shading shows the drain after {seconds} s." if span > seconds + 1 else ""
    (out / "chart.html").write_text(f"""<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} · {rate} requests/s</title>
<style>
:root {{
  --ink:#102639; --rule:#c9d5df; --drain:#eef2f6;
  --p50:#006667; --p99:#b33613; --space:8px;
}}
body {{ margin:0 auto; padding:calc(3 * var(--space)); max-width:960px;
  font:16px/1.5 system-ui,sans-serif; color:var(--ink); font-variant-numeric:tabular-nums }}
h1 {{ font-size:24px; margin:0 }}
p {{ margin:var(--space) 0 }}
strong {{ margin-right:var(--space) }}
figure {{ margin:calc(3 * var(--space)) 0; display:grid; grid-template-columns:auto 1fr;
  gap:var(--space) }}
aside,footer {{ display:flex; justify-content:space-between }}
aside {{ flex-direction:column; text-align:right; margin:-12px 0 }}
footer {{ grid-column:2 }}
svg {{ width:100%; height:clamp(240px,45vh,480px) }}
</style>
<h1>{title} · {rate} requests/s</h1>
<p>HTTP latency in ms · <strong style="color:var(--p50)">p50</strong>
<strong style="color:var(--p99)">p99</strong></p>
<figure>
<aside>{labels}</aside>
<svg role="img" aria-label="Latency per second" viewBox="0 0 1000 400" preserveAspectRatio="none">
{chr(10).join(svg)}
</svg>
<footer>{ticks}</footer>
</figure>
<p>Seconds from load start. Each point groups successful responses by completion time.{note}</p>
<p>k6 dropped {data['dropped']:,} arrivals. {data.get('unfinished', 0):,} requests were unfinished.
HTTP errors came to {data['errors']:,}.</p>
</html>
""")


if __name__ == "__main__":
    for path in Path("results").rglob("timeline.csv"):
        if not path.parent.name.startswith("08-"):
            render(path.parent)
