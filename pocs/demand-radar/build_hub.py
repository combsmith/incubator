#!/usr/bin/env python3
"""Build the Incubator Funnel & Portfolio Hub (`_site/index.html`).

Reads `ideas/*/brief.md` frontmatter (skipping `_TEMPLATE`), `output/dashboard-data.json`,
and `output/promotion-queue.md`, HTML-escaping every dynamic value, and emits a clean,
responsive, self-contained HTML page with the CombSmith GA4 loader and a prominent link
to `demand-radar/`.
"""

import html
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(HERE))
DEFAULT_IDEAS = os.path.join(REPO_ROOT, "ideas")
DEFAULT_DATA = os.path.join(HERE, "output", "dashboard-data.json")
DEFAULT_QUEUE = os.path.join(HERE, "output", "promotion-queue.md")
DEFAULT_OUT = os.path.join(REPO_ROOT, "_site", "index.html")
URL_RE = re.compile(r"https://[A-Za-z0-9._~:/?#@!$&'*+,;=%-]+")


def _parse_frontmatter(text):
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    meta = {}
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        meta[k.strip().lower()] = v.split("#", 1)[0].strip().strip("\"'")
    return meta


def _bullet_value(text, label_prefix):
    want = label_prefix.lower()
    for raw in text.splitlines():
        if not raw.startswith("-"):
            continue
        rest = raw[1:]
        if not rest or not rest[0].isspace():
            continue
        rest = rest.lstrip()
        if not rest.startswith("**"):
            continue
        close = rest.find("**", 2)
        if close == -1:
            continue
        if rest[2:close].lower().startswith(want):
            return rest[close + 2 :].strip()
    return ""


def _first_https(text):
    match = URL_RE.search(text or "")
    return match.group(0).rstrip(".,;") if match else ""


def _classify_stage(fm_status, body_status):
    combined = f"{fm_status} {body_status}".lower()
    if "graduated" in combined:
        return "graduated"
    if "parked" in combined or "declined" in combined:
        return "parked"
    if fm_status.lower() == "final" or "ready-for-decision" in combined or "approved" in combined:
        return "complete"
    return "draft"


def _extract_title(text, fallback):
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("# "):
            heading = line[2:].strip()
            for prefix in ("Decision Brief — ", "Decision Brief - "):
                if heading.startswith(prefix):
                    heading = heading[len(prefix) :].strip()
                    break
            return heading or fallback
    return fallback


def _parse_brief(slug_name, brief_path):
    with open(brief_path, encoding="utf-8") as f:
        text = f.read()
    fm = _parse_frontmatter(text)
    title = _extract_title(text, slug_name)
    body_status = _bullet_value(text, "Status:").strip("`")
    disc_url = _first_https(_bullet_value(text, "Source Discussion:"))
    repo_line = _bullet_value(text, "Graduated repo") or _bullet_value(text, "Source repo")
    repo_url = _first_https(repo_line)
    updated = _bullet_value(text, "Last updated:")
    stage = _classify_stage(fm.get("status", ""), body_status)
    return {
        "slug": slug_name,
        "title": title,
        "stage": stage,
        "statusLabel": body_status or fm.get("status") or "draft",
        "updated": updated,
        "discussionUrl": disc_url,
        "repoUrl": repo_url,
        "ideaUrl": f"https://github.com/combsmith/incubator/tree/main/ideas/{slug_name}",
    }


def _load_ideas(ideas_dir):
    if not os.path.isdir(ideas_dir):
        return []
    items = []
    for name in sorted(os.listdir(ideas_dir)):
        if name.startswith("_") or name.startswith("."):
            continue
        brief = os.path.join(ideas_dir, name, "brief.md")
        if os.path.isfile(brief):
            items.append(_parse_brief(name, brief))
    return items


def _count_opportunities(data_path):
    if not os.path.isfile(data_path):
        return 0
    try:
        with open(data_path, encoding="utf-8") as f:
            data = json.load(f)
        return len(data) if isinstance(data, list) else 0
    except (OSError, json.JSONDecodeError):
        return 0


def _count_queue(queue_path):
    if not os.path.isfile(queue_path):
        return 0
    try:
        with open(queue_path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return 0
    fm = _parse_frontmatter(text)
    val = fm.get("entries", "")
    return int(val) if val.isdigit() else 0


def _esc(val):
    return html.escape(str(val or ""), quote=True)


def _render_card(item):
    links = [f'<a href="{_esc(item["ideaUrl"])}">Package</a>']
    if item["discussionUrl"].startswith("https://"):
        links.append(f'<a href="{_esc(item["discussionUrl"])}">Discussion</a>')
    if item["repoUrl"].startswith("https://"):
        links.append(f'<a href="{_esc(item["repoUrl"])}">Repository</a>')
    updated = f'<span class="meta">Updated {_esc(item["updated"])}</span>' if item["updated"] else ""
    return (
        f'<article class="card stage-{_esc(item["stage"])}">'
        f'<div class="card-top"><h3>{_esc(item["title"])}</h3>'
        f'<span class="badge">{_esc(item["statusLabel"])}</span></div>'
        f'<p class="slug"><code>{_esc(item["slug"])}</code> {updated}</p>'
        f'<div class="links">{" · ".join(links)}</div>'
        "</article>"
    )


def build(ideas_dir=DEFAULT_IDEAS, data_path=DEFAULT_DATA, queue_path=DEFAULT_QUEUE, out_path=DEFAULT_OUT):
    """Build `_site/index.html` from incubator idea briefs, dashboard data, and promotion queue."""
    ideas = _load_ideas(ideas_dir)
    opp_count = _count_opportunities(data_path)
    queue_count = _count_queue(queue_path)
    complete_count = sum(1 for i in ideas if i["stage"] == "complete")
    graduated_count = sum(1 for i in ideas if i["stage"] == "graduated")
    parked_count = sum(1 for i in ideas if i["stage"] == "parked")
    cards_html = "\n    ".join(_render_card(i) for i in ideas) or '<p class="empty">No idea briefs found.</p>'

    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="canonical" href="https://incubator.combsmith.com/">
<title>CombSmith Incubator — Funnel &amp; Portfolio</title>
<script async src="https://www.googletagmanager.com/gtag/js?id=G-RKM2V4WQ9D"></script>
<script>
  window.dataLayer = window.dataLayer || [];
  function gtag(){{dataLayer.push(arguments);}}
  gtag('js', new Date());
  gtag('config', 'G-RKM2V4WQ9D');
</script>
<style>
  :root {{ color-scheme: light dark; --bg: #0f172a; --card: #1e293b; --fg: #f8fafc; --muted: #94a3b8; --accent: #38bdf8; --border: #334155; }}
  @media (prefers-color-scheme: light) {{ :root {{ --bg: #f8fafc; --card: #ffffff; --fg: #0f172a; --muted: #475569; --accent: #0284c7; --border: #cbd5e1; }} }}
  body {{ margin: 0; font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--fg); line-height: 1.5; }}
  main {{ max-width: 980px; margin: 0 auto; padding: 2rem 1.25rem 3rem; }}
  header {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 1rem; margin-bottom: 1.75rem; }}
  h1 {{ margin: 0; font-size: 1.75rem; }}
  .subtitle {{ margin: 0.25rem 0 0; color: var(--muted); }}
  .cta {{ display: inline-block; padding: 0.65rem 1.1rem; border-radius: 0.5rem; background: var(--accent); color: #ffffff; text-decoration: none; font-weight: 600; }}
  .stats {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 0.85rem; margin-bottom: 2rem; }}
  .stat {{ background: var(--card); border: 1px solid var(--border); border-radius: 0.65rem; padding: 0.9rem 1rem; }}
  .stat .num {{ font-size: 1.65rem; font-weight: 700; display: block; }}
  .stat .lbl {{ font-size: 0.85rem; color: var(--muted); }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 1rem; }}
  .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 0.65rem; padding: 1rem 1.1rem; }}
  .card-top {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 0.5rem; }}
  .card h3 {{ margin: 0; font-size: 1.05rem; }}
  .badge {{ font-size: 0.75rem; padding: 0.15rem 0.45rem; border-radius: 999px; border: 1px solid var(--border); color: var(--muted); white-space: nowrap; }}
  .slug {{ margin: 0.4rem 0 0.75rem; color: var(--muted); font-size: 0.85rem; }}
  .links a {{ color: var(--accent); text-decoration: none; font-size: 0.9rem; }}
  .links a:hover {{ text-decoration: underline; }}
</style>
</head>
<body>
<main>
  <header>
    <div>
      <h1>CombSmith Incubator</h1>
      <p class="subtitle">Evidence-backed idea funnel and active incubation portfolio.</p>
    </div>
    <a class="cta" href="demand-radar/">Open DemandRadar Dashboard &rarr;</a>
  </header>

  <section class="stats" aria-label="Funnel stage counters">
    <div class="stat"><span class="num">{opp_count}</span><span class="lbl">Scored Opportunities</span></div>
    <div class="stat"><span class="num">{queue_count}</span><span class="lbl">Promotion Queue</span></div>
    <div class="stat"><span class="num">{complete_count}</span><span class="lbl">Complete / Active Packages</span></div>
    <div class="stat"><span class="num">{graduated_count}</span><span class="lbl">Graduated</span></div>
    <div class="stat"><span class="num">{parked_count}</span><span class="lbl">Parked</span></div>
  </section>

  <section aria-label="Portfolio">
    <h2>Portfolio</h2>
    <div class="grid">
    {cards_html}
    </div>
  </section>
</main>
</body>
</html>
"""
    parent = os.path.dirname(out_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(page)
    print(f"wrote {out_path} ({len(ideas)} ideas, {opp_count} opportunities, {queue_count} queued)")
    return out_path


def main():
    # Output path is intentionally fixed (never read from argv) to match the other
    # DemandRadar stages and avoid path-injection sinks.
    build(out_path=DEFAULT_OUT)


if __name__ == "__main__":
    main()
