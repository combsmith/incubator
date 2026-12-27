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
from datetime import date as date_cls

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(HERE))
DEFAULT_IDEAS = os.path.join(REPO_ROOT, "ideas")
DEFAULT_DATA = os.path.join(HERE, "output", "dashboard-data.json")
DEFAULT_QUEUE = os.path.join(HERE, "output", "promotion-queue.md")
DEFAULT_OUT = os.path.join(REPO_ROOT, "_site", "index.html")
URL_RE = re.compile(r"https://[A-Za-z0-9._~:/?#@!$&'*+,;=%-]+")
REPO_SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def _unquote_scalar(val, quote):
    out = []
    i = 1
    while i < len(val):
        ch = val[i]
        if quote == '"' and ch == "\\" and i + 1 < len(val):
            out.append(val[i + 1])
            i += 2
        elif ch == quote:
            if quote == "'" and val[i : i + 2] == "''":
                out.append("'")
                i += 2
                continue
            break
        else:
            out.append(ch)
            i += 1
    return "".join(out).strip()


def _strip_inline_comment(val):
    if val.startswith("#"):
        return ""
    return re.sub(r"(?<=\s)#.*$", "", val).strip()


def _parse_scalar(raw):
    val = raw.strip()
    if not val:
        return ""
    if val[0] in ('"', "'"):
        return _unquote_scalar(val, val[0])
    return _strip_inline_comment(val)


def _parse_frontmatter(text):
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    meta = {}
    for line in lines[1:]:
        clean = line.rstrip("\r")
        stripped = clean.strip()
        if stripped == "---":
            break
        if not stripped or stripped.startswith("#") or clean[0].isspace() or ":" not in clean:
            continue
        k, v = clean.split(":", 1)
        key = k.strip().lower()
        if key:
            meta[key] = _parse_scalar(v)
    return meta


def _valid_repo_slug(value):
    slug = (value or "").strip()
    if not REPO_SLUG_RE.fullmatch(slug):
        return ""
    owner, repo = slug.split("/", 1)
    if owner in (".", "..") or repo in (".", ".."):
        return ""
    return slug


def _valid_iso_date(value):
    text = (value or "").strip()
    if not text:
        return ""
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", text):
        return ""
    try:
        date_cls.fromisoformat(text)
        return text
    except ValueError:
        return ""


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
    if fm_status.lower() in ("graduated", "parked"):
        return fm_status.lower()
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
    fm_status = fm.get("status", "")
    stage = _classify_stage(fm_status, body_status)
    disc_url = _first_https(_bullet_value(text, "Source Discussion:"))
    parked_reason = fm.get("parked_reason", "").strip()
    updated = _bullet_value(text, "Last updated:")
    if stage == "parked":
        graduated_repo = ""
        graduated_at = ""
        repo_url = ""
    elif stage == "graduated":
        graduated_repo = _valid_repo_slug(fm.get("graduated_repo", ""))
        graduated_at = _valid_iso_date(fm.get("graduated_at", ""))
        repo_line = _bullet_value(text, "Graduated repo") or _bullet_value(text, "Source repo")
        repo_url = f"https://github.com/{graduated_repo}" if graduated_repo else _first_https(repo_line)
    else:
        graduated_repo = ""
        graduated_at = ""
        repo_line = _bullet_value(text, "Source repo")
        repo_url = _first_https(repo_line)
    fm_lower = fm_status.lower()
    if fm_lower in ("graduated", "parked"):
        status_label = fm_status
    elif fm_lower == "final" and body_status.lower() in ("", "draft"):
        status_label = fm_status
    else:
        status_label = body_status or fm_status or "draft"
    return {
        "slug": slug_name,
        "title": title,
        "stage": stage,
        "statusLabel": status_label,
        "updated": updated,
        "discussionUrl": disc_url,
        "repoUrl": repo_url,
        "graduatedRepo": graduated_repo,
        "graduatedAt": graduated_at,
        "parkedReason": parked_reason,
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
    meta_parts = []
    if item["updated"]:
        meta_parts.append(f"Updated {_esc(item['updated'])}")
    if item["stage"] == "graduated" and item["graduatedAt"]:
        meta_parts.append(f"Graduated {_esc(item['graduatedAt'])}")
    meta_html = f'<span class="meta">{" · ".join(meta_parts)}</span>' if meta_parts else ""
    reason_html = (
        f'<p class="reason">{_esc(item["parkedReason"])}</p>'
        if item["stage"] == "parked" and item["parkedReason"]
        else ""
    )
    return (
        f'<article class="card stage-{_esc(item["stage"])}">'
        f'<div class="card-top"><h3>{_esc(item["title"])}</h3>'
        f'<span class="badge">{_esc(item["statusLabel"])}</span></div>'
        f'<p class="slug"><code>{_esc(item["slug"])}</code> {meta_html}</p>'
        f"{reason_html}"
        f'<div class="links">{" · ".join(links)}</div>'
        "</article>"
    )


def _render_funnel_bar(ideas):
    active_count = sum(1 for i in ideas if i["stage"] == "complete")
    graduated_items = [i for i in ideas if i["stage"] == "graduated"]
    parked_count = sum(1 for i in ideas if i["stage"] == "parked")
    draft_count = sum(1 for i in ideas if i["stage"] == "draft")
    total = len(ideas)
    segments = [
        ("active", "Complete / Active", active_count),
        ("graduated", "Graduated", len(graduated_items)),
        ("parked", "Parked", parked_count),
    ]
    if draft_count:
        segments.append(("draft", "Draft", draft_count))
    bar_parts = []
    if total > 0:
        for key, label, count in segments:
            if count <= 0:
                continue
            pct = (count / total) * 100.0
            bar_parts.append(
                f'<span class="seg seg-{key}" style="width: {pct:.1f}%" title="{_esc(label)}: {count}"></span>'
            )
    legend_parts = [
        f'<span class="leg"><span class="dot seg-{key}"></span>{_esc(label)}: <strong>{count}</strong></span>'
        for key, label, count in segments
    ]
    grad_links = []
    for item in graduated_items:
        repo = item["graduatedRepo"]
        if not repo:
            continue
        url = f"https://github.com/{repo}"
        suffix = f" ({_esc(item['graduatedAt'])})" if item["graduatedAt"] else ""
        grad_links.append(f'<a href="{_esc(url)}">{_esc(repo)}</a>{suffix}')
    grad_html = f'<p class="grad-links">Graduated repos: {" · ".join(grad_links)}</p>' if grad_links else ""
    aria = f"Portfolio lifecycle: {active_count} complete or active, {len(graduated_items)} graduated, {parked_count} parked"
    if draft_count:
        aria += f", {draft_count} draft"
    return (
        '<section class="funnel" aria-label="Portfolio lifecycle funnel">'
        "<h2>Portfolio Lifecycle</h2>"
        f'<div class="funnel-bar" role="img" aria-label="{_esc(aria)}">{"".join(bar_parts)}</div>'
        f'<div class="funnel-legend">{" ".join(legend_parts)}</div>'
        f"{grad_html}"
        "</section>"
    )


def build(ideas_dir=DEFAULT_IDEAS, data_path=DEFAULT_DATA, queue_path=DEFAULT_QUEUE, out_path=DEFAULT_OUT):
    """Build `_site/index.html` from incubator idea briefs, dashboard data, and promotion queue."""
    ideas = _load_ideas(ideas_dir)
    opp_count = _count_opportunities(data_path)
    queue_count = _count_queue(queue_path)
    complete_count = sum(1 for i in ideas if i["stage"] == "complete")
    graduated_count = sum(1 for i in ideas if i["stage"] == "graduated")
    parked_count = sum(1 for i in ideas if i["stage"] == "parked")
    funnel_html = _render_funnel_bar(ideas)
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
  :root {{ color-scheme: light dark; --bg: #0f172a; --card: #1e293b; --fg: #f8fafc; --muted: #94a3b8; --accent: #38bdf8; --border: #334155; --active: #0ea5e9; --graduated: #22c55e; --parked: #f59e0b; --draft: #64748b; }}
  @media (prefers-color-scheme: light) {{ :root {{ --bg: #f8fafc; --card: #ffffff; --fg: #0f172a; --muted: #475569; --accent: #0284c7; --border: #cbd5e1; }} }}
  body {{ margin: 0; font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--fg); line-height: 1.5; }}
  main {{ max-width: 980px; margin: 0 auto; padding: 2rem 1.25rem 3rem; }}
  header {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 1rem; margin-bottom: 1.75rem; }}
  h1 {{ margin: 0; font-size: 1.75rem; }}
  .subtitle {{ margin: 0.25rem 0 0; color: var(--muted); }}
  .cta {{ display: inline-block; padding: 0.65rem 1.1rem; border-radius: 0.5rem; background: var(--accent); color: #ffffff; text-decoration: none; font-weight: 600; }}
  .stats {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 0.85rem; margin-bottom: 1.5rem; }}
  .stat {{ background: var(--card); border: 1px solid var(--border); border-radius: 0.65rem; padding: 0.9rem 1rem; }}
  .stat .num {{ font-size: 1.65rem; font-weight: 700; display: block; }}
  .stat .lbl {{ font-size: 0.85rem; color: var(--muted); }}
  .funnel {{ background: var(--card); border: 1px solid var(--border); border-radius: 0.65rem; padding: 1rem 1.15rem; margin-bottom: 2rem; }}
  .funnel h2 {{ margin: 0 0 0.75rem; font-size: 1rem; }}
  .funnel-bar {{ display: flex; height: 0.75rem; border-radius: 999px; overflow: hidden; background: var(--border); }}
  .seg {{ display: block; height: 100%; }}
  .seg-active {{ background: var(--active); }}
  .seg-graduated {{ background: var(--graduated); }}
  .seg-parked {{ background: var(--parked); }}
  .seg-draft {{ background: var(--draft); }}
  .funnel-legend {{ display: flex; flex-wrap: wrap; gap: 0.75rem 1.25rem; margin-top: 0.75rem; font-size: 0.88rem; color: var(--muted); }}
  .leg {{ display: inline-flex; align-items: center; gap: 0.4rem; }}
  .leg strong {{ color: var(--fg); }}
  .dot {{ display: inline-block; width: 0.65rem; height: 0.65rem; border-radius: 999px; }}
  .grad-links {{ margin: 0.65rem 0 0; font-size: 0.88rem; color: var(--muted); }}
  .grad-links a {{ color: var(--accent); text-decoration: none; }}
  .grad-links a:hover {{ text-decoration: underline; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 1rem; }}
  .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 0.65rem; padding: 1rem 1.1rem; }}
  .card-top {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 0.5rem; }}
  .card h3 {{ margin: 0; font-size: 1.05rem; }}
  .badge {{ font-size: 0.75rem; padding: 0.15rem 0.45rem; border-radius: 999px; border: 1px solid var(--border); color: var(--muted); white-space: nowrap; }}
  .slug {{ margin: 0.4rem 0 0.75rem; color: var(--muted); font-size: 0.85rem; }}
  .reason {{ margin: 0 0 0.75rem; color: var(--muted); font-size: 0.84rem; }}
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

  {funnel_html}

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
