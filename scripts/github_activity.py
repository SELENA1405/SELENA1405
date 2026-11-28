#!/usr/bin/env python3
"""Generate assets/github-activity.svg: a self-made GitHub stats card.

Fetches data from the GitHub GraphQL API (token in GH_TOKEN) or reads it from
a local JSON file with --sample, then draws three cards into one SVG:
GitHub stats, Top languages and Contribution activity.

Standard library only.

    GH_TOKEN=... python scripts/github_activity.py --user SELENA1405
    python scripts/github_activity.py --sample sample.json

Sample JSON shape (the same shape the API data is normalised into):

    {
      "login": "octocat",
      "total_contributions": 1234,
      "commits": 900,
      "pull_requests": 40,
      "repos": 12,
      "stars": 30,
      "languages": [{"name": "Python", "color": "#3572A5", "size": 123456}],
      "days": [{"date": "2025-11-30", "count": 3}, ...]
    }
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape

API_URL = "https://api.github.com/graphql"
ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = ROOT / "assets" / "github-activity.svg"

# ---------------------------------------------------------------- data ----

CONTRIB_QUERY = """
query($login: String!) {
  user(login: $login) {
    login
    contributionsCollection {
      totalCommitContributions
      totalPullRequestContributions
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount } }
      }
    }
  }
}
"""

REPO_QUERY = """
query($login: String!, $cursor: String) {
  user(login: $login) {
    repositories(first: 50, after: $cursor, ownerAffiliations: OWNER,
                 isFork: false, privacy: PUBLIC) {
      totalCount
      pageInfo { hasNextPage endCursor }
      nodes {
        stargazerCount
        languages(first: 50, orderBy: {field: SIZE, direction: DESC}) {
          edges { size node { name color } }
        }
      }
    }
  }
}
"""


def graphql(token: str, query: str, variables: dict) -> dict:
    body = json.dumps({"query": query, "variables": variables}).encode()
    req = urllib.request.Request(
        API_URL,
        data=body,
        headers={
            "Authorization": f"bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "github-activity-card",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            payload = json.load(resp)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        raise SystemExit(f"GitHub API error {exc.code}: {detail}") from exc
    if payload.get("errors"):
        raise SystemExit(f"GitHub API error: {json.dumps(payload['errors'])}")
    return payload["data"]


def fetch(user: str, token: str) -> dict:
    data = graphql(token, CONTRIB_QUERY, {"login": user})
    u = data.get("user")
    if not u:
        raise SystemExit(f"GitHub user not found: {user}")
    cc = u["contributionsCollection"]
    cal = cc["contributionCalendar"]
    days = [
        {"date": d["date"], "count": d["contributionCount"]}
        for w in cal["weeks"]
        for d in w["contributionDays"]
    ]

    repos = stars = 0
    langs: dict[str, dict] = {}
    cursor = None
    while True:
        page = graphql(token, REPO_QUERY, {"login": user, "cursor": cursor})
        rp = page["user"]["repositories"]
        repos = rp["totalCount"]
        for node in rp["nodes"]:
            stars += node["stargazerCount"]
            for edge in node["languages"]["edges"]:
                name = edge["node"]["name"]
                entry = langs.setdefault(
                    name, {"name": name, "color": edge["node"]["color"], "size": 0}
                )
                entry["size"] += edge["size"]
        if not rp["pageInfo"]["hasNextPage"]:
            break
        cursor = rp["pageInfo"]["endCursor"]

    return {
        "login": u["login"],
        "total_contributions": cal["totalContributions"],
        "commits": cc["totalCommitContributions"],
        "pull_requests": cc["totalPullRequestContributions"],
        "repos": repos,
        "stars": stars,
        "languages": sorted(langs.values(), key=lambda x: -x["size"]),
        "days": days,
    }


# ------------------------------------------------------------- metrics ----


def streaks(days: list[dict]) -> tuple[int, int]:
    """Return (current, longest) streaks from a list of {date, count}."""
    ordered = sorted(days, key=lambda d: d["date"])
    counts = [d["count"] for d in ordered]

    longest = run = 0
    for c in counts:
        run = run + 1 if c > 0 else 0
        longest = max(longest, run)

    current = 0
    i = len(counts) - 1
    if i >= 0 and counts[i] == 0:  # nothing yet today: count from yesterday
        i -= 1
    while i >= 0 and counts[i] > 0:
        current += 1
        i -= 1
    return current, longest


def weekly(days: list[dict]) -> list[tuple[dt.date, int, list[dt.date]]]:
    """Group days into Sunday-start weeks: (week start, total, dates)."""
    weeks: dict[dt.date, list] = {}
    for d in sorted(days, key=lambda d: d["date"]):
        day = dt.date.fromisoformat(d["date"])
        start = day - dt.timedelta(days=(day.weekday() + 1) % 7)
        entry = weeks.setdefault(start, [0, []])
        entry[0] += d["count"]
        entry[1].append(day)
    return [(k, v[0], v[1]) for k, v in sorted(weeks.items())]


# ----------------------------------------------------------------- svg ----

W, H = 1690, 880
SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'Noto Sans', Helvetica, Arial, sans-serif"
MONO = "ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, 'Liberation Mono', monospace"
TEXT = "#1f2328"
GREY = "#57606a"
BORDER = "#d0d7de"
GRID = "#eaeef2"

STAT_COLORS = ["#8b5cf6", "#60a5fa", "#5ccf9f", "#f2c94c", "#ec6fa8", "#ee6b73"]
RAINBOW = ["#8b5cf6", "#60a5fa", "#2dd4bf", "#5ccf9f", "#f2c94c", "#fb923c", "#ec6fa8"]
PINK, YELLOW = "#ec6fa8", "#f2c94c"

# Layout: outer margin 20, gap 20. The top cards share the bottom card's
# left and right edges exactly.
MARGIN = GAP = 20
TOP_Y, TOP_H = MARGIN, 410
LEFT_X, LEFT_W = MARGIN, 950
RIGHT_X = LEFT_X + LEFT_W + GAP
RIGHT_W = W - MARGIN - RIGHT_X
BOT_X, BOT_Y = MARGIN, TOP_Y + TOP_H + GAP
BOT_W, BOT_H = W - 2 * MARGIN, H - MARGIN - (TOP_Y + TOP_H + GAP)
PAD = 36


def fmt(n: float) -> str:
    return f"{int(n):,}"


def plural(n: int, word: str) -> str:
    return f"{fmt(n)} {word}" if n == 1 else f"{fmt(n)} {word}s"


def text(x, y, s, size, *, fill=TEXT, family=SANS, weight=400, anchor="start",
         spacing=None, halo=False) -> str:
    extra = f' letter-spacing="{spacing}"' if spacing is not None else ""
    el = (
        f'<text x="{x:.1f}" y="{y:.1f}" font-family="{family}" font-size="{size}" '
        f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}"{extra}>'
        f"{escape(str(s))}</text>"
    )
    if halo:  # white outline underneath so the text stays readable over gridlines
        under = el.replace(f'fill="{fill}"', 'fill="#ffffff" stroke="#ffffff" '
                           'stroke-width="6" stroke-linejoin="round"', 1)
        return under + el
    return el


def card(x, y, w, h, title, note) -> list[str]:
    return [
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" ry="16" '
        f'fill="#ffffff" stroke="{BORDER}" stroke-width="1.5"/>',
        text(x + PAD, y + 58, title, 24, weight=600),
        text(x + w - PAD, y + 56, note, 14, fill=GREY, family=MONO, anchor="end",
             spacing=0.5),
    ]


def stats_card(d: dict, current: int, longest: int) -> list[str]:
    out = card(LEFT_X, TOP_Y, LEFT_W, TOP_H, "GitHub stats", f"@{d['login'].upper()}")
    stats = [
        ("CONTRIBUTIONS", d["total_contributions"], "last 12 months"),
        ("COMMITS", d["commits"], "last 12 months"),
        ("PULL REQUESTS", d["pull_requests"], "last 12 months"),
        ("PUBLIC REPOS", d["repos"], plural(d["stars"], "star")),
        ("CURRENT STREAK", current, "day" if current == 1 else "days"),
        ("LONGEST STREAK", longest, "day" if longest == 1 else "days"),
    ]
    col_w = (LEFT_W - 2 * PAD) / 3
    for i, (label, value, sub) in enumerate(stats):
        cx = LEFT_X + PAD + (i % 3) * col_w
        cy = TOP_Y + 102 + (i // 3) * 150
        out += [
            f'<rect x="{cx:.1f}" y="{cy}" width="4" height="108" rx="2" '
            f'fill="{STAT_COLORS[i]}"/>',
            text(cx + 22, cy + 16, label, 13, fill=GREY, family=MONO, weight=600,
                 spacing=1.8),
            text(cx + 20, cy + 72, fmt(value), 46, family=MONO, weight=700,
                 spacing=-1),
            text(cx + 22, cy + 102, sub, 15, fill=GREY),
        ]
    return out


def pct_label(p: float) -> str:
    if 0 < p < 0.1:
        return "<0.1%"
    return f"{p:.1f}%"


def languages_card(d: dict) -> list[str]:
    out = card(RIGHT_X, TOP_Y, RIGHT_W, TOP_H, "Top languages",
               "public repos, by code size")
    langs = [l for l in d["languages"] if l["size"] > 0]
    total = sum(l["size"] for l in langs)
    bx, by, bw, bh = RIGHT_X + PAD, TOP_Y + 104, RIGHT_W - 2 * PAD, 14
    if not total:
        out.append(f'<rect x="{bx}" y="{by}" width="{bw}" height="{bh}" rx="7" fill="{GRID}"/>')
        out.append(text(bx, by + 70, "No language data yet", 17, fill=GREY))
        return out

    shown = langs[:7]
    rest = total - sum(l["size"] for l in shown)

    # Stacked bar, clipped to a rounded rect, with hairline gaps between parts.
    out.append(f'<clipPath id="langbar"><rect x="{bx}" y="{by}" width="{bw}" '
               f'height="{bh}" rx="7" ry="7"/></clipPath>')
    out.append(f'<g clip-path="url(#langbar)"><rect x="{bx}" y="{by}" width="{bw}" '
               f'height="{bh}" fill="{GRID}"/>')
    x = float(bx)
    parts = [(l["color"] or "#8b949e", l["size"]) for l in shown]
    if rest > 0:
        parts.append(("#c9d1d9", rest))
    for color, size in parts:
        w = bw * size / total
        out.append(f'<rect x="{x:.2f}" y="{by}" width="{w:.2f}" height="{bh}" fill="{color}"/>')
        x += w
    x = float(bx)
    for _, size in parts[:-1]:
        x += bw * size / total
        out.append(f'<rect x="{x - 1:.2f}" y="{by}" width="2" height="{bh}" fill="#ffffff"/>')
    out.append("</g>")

    # Legend: two columns, filled top-to-bottom.
    col_gap = 48
    col_w = (bw - col_gap) / 2
    per_col = (len(shown) + 1) // 2
    for i, lang in enumerate(shown):
        col, row = divmod(i, per_col)
        lx = bx + col * (col_w + col_gap)
        ly = TOP_Y + 182 + row * 56
        name = lang["name"] if len(lang["name"]) <= 22 else lang["name"][:21] + "…"
        out += [
            f'<circle cx="{lx + 6:.1f}" cy="{ly - 6}" r="6" fill="{lang["color"] or "#8b949e"}"/>',
            text(lx + 22, ly, name, 17),
            text(lx + col_w, ly, pct_label(100 * lang["size"] / total), 16,
                 family=MONO, weight=600, anchor="end"),
            f'<line x1="{lx:.1f}" y1="{ly + 20}" x2="{lx + col_w:.1f}" y2="{ly + 20}" '
            f'stroke="{GRID}" stroke-width="1"/>',
        ]
    return out


def monotone_path(pts: list[tuple[float, float]]) -> str:
    """Monotone cubic (Fritsch-Carlson / d3 curveMonotoneX) as SVG path data.

    Tangents are limited so the curve never overshoots its data points, which
    keeps a line over non-negative values from dipping below the baseline.
    """
    n = len(pts)
    if n == 0:
        return ""
    if n == 1:
        return f"M{pts[0][0]:.2f},{pts[0][1]:.2f}"
    h = [pts[i + 1][0] - pts[i][0] for i in range(n - 1)]
    s = [(pts[i + 1][1] - pts[i][1]) / h[i] for i in range(n - 1)]
    m = [0.0] * n
    m[0], m[-1] = s[0], s[-1]
    for i in range(1, n - 1):
        s0, s1 = s[i - 1], s[i]
        if s0 * s1 <= 0:
            m[i] = 0.0
        else:
            p = (s0 * h[i] + s1 * h[i - 1]) / (h[i - 1] + h[i])
            sign = 1 if s0 > 0 else -1
            m[i] = sign * min(abs(s0), abs(s1), 0.5 * abs(p)) * 2
    d = [f"M{pts[0][0]:.2f},{pts[0][1]:.2f}"]
    for i in range(n - 1):
        (x0, y0), (x1, y1) = pts[i], pts[i + 1]
        dx = h[i] / 3
        d.append(
            f"C{x0 + dx:.2f},{y0 + m[i] * dx:.2f} "
            f"{x1 - dx:.2f},{y1 - m[i + 1] * dx:.2f} {x1:.2f},{y1:.2f}"
        )
    return " ".join(d)


def activity_card(d: dict) -> list[str]:
    total = d["total_contributions"]
    out = card(BOT_X, BOT_Y, BOT_W, BOT_H, "Contribution activity",
               f"{plural(total, 'contribution')} in the last year · per week")
    weeks = weekly(d["days"])
    left, right = BOT_X + 96, BOT_X + BOT_W - PAD - 4
    top, bottom = BOT_Y + 112, BOT_Y + BOT_H - 72

    peak = max((w[1] for w in weeks), default=0)
    ymax = max(4, -(-peak // 4) * 4)  # round up to a multiple of 4

    def py(v: float) -> float:
        return bottom - (bottom - top) * v / ymax

    for k in range(5):
        v = ymax * k // 4
        y = py(v)
        out.append(f'<line x1="{left}" y1="{y:.1f}" x2="{right}" y2="{y:.1f}" '
                   f'stroke="{GRID if k else BORDER}" stroke-width="1"/>')
        out.append(text(left - 16, y + 4.5, fmt(v), 13, fill=GREY, family=MONO,
                        anchor="end"))

    if not weeks:
        return out

    n = len(weeks)
    step = (right - left) / max(1, n - 1)
    pts = [(left + i * step, py(w[1])) for i, w in enumerate(weeks)]

    # Month labels under the week that contains the 1st of each month.
    last_x = -1e9
    for i, (_, _, dates) in enumerate(weeks):
        first = next((x for x in dates if x.day == 1), None)
        if first is None or pts[i][0] - last_x < 56:
            continue
        last_x = pts[i][0]
        out.append(text(pts[i][0], bottom + 32, first.strftime("%b"), 13,
                        fill=GREY, family=MONO, anchor="middle"))

    stops = "".join(
        f'<stop offset="{i / (len(RAINBOW) - 1):.3f}" stop-color="{c}"/>'
        for i, c in enumerate(RAINBOW)
    )
    out.append(f'<linearGradient id="rainbow" gradientUnits="userSpaceOnUse" '
               f'x1="{left}" y1="0" x2="{right}" y2="0">{stops}</linearGradient>')
    line = monotone_path(pts)
    area = f"{line} L{pts[-1][0]:.2f},{bottom} L{pts[0][0]:.2f},{bottom} Z"
    out.append(f'<path d="{area}" fill="url(#rainbow)" fill-opacity="0.10"/>')
    out.append(f'<path d="{line}" fill="none" stroke="url(#rainbow)" stroke-width="3" '
               f'stroke-linecap="round" stroke-linejoin="round"/>')

    # Latest week: small yellow dot. Best week: hollow pink ring + label.
    lx, ly = pts[-1]
    out.append(f'<circle cx="{lx:.2f}" cy="{ly:.2f}" r="5" fill="{YELLOW}" '
               f'stroke="#ffffff" stroke-width="2"/>')
    if peak > 0:
        bi = max(range(n), key=lambda i: (weeks[i][1], -i))
        bx, by = pts[bi]
        out.append(f'<circle cx="{bx:.2f}" cy="{by:.2f}" r="7" fill="#ffffff" '
                   f'stroke="{PINK}" stroke-width="3"/>')
        anchor, tx = "middle", bx
        if bx - left < 90:
            anchor, tx = "start", bx - 8
        elif right - bx < 90:
            anchor, tx = "end", bx + 8
        out.append(text(tx, by - 18, f"{fmt(peak)} · best week", 14, family=MONO,
                        weight=600, anchor=anchor, halo=True))
    return out


def render(d: dict) -> str:
    current, longest = streaks(d["days"])
    body = stats_card(d, current, longest) + languages_card(d) + activity_card(d)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="100%" viewBox="0 0 {W} {H}" '
        f'role="img" aria-labelledby="title">\n'
        f'<title id="title">GitHub stats, top languages and contribution activity '
        f'for {escape(d["login"])}</title>\n'
        + "\n".join(body)
        + "\n</svg>\n"
    )


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--user", help="GitHub login to fetch (needs GH_TOKEN)")
    src.add_argument("--sample", type=Path, help="render from a local JSON file instead")
    ap.add_argument("--output", type=Path, default=DEFAULT_OUTPUT,
                    help=f"SVG path (default: {DEFAULT_OUTPUT.relative_to(ROOT)})")
    args = ap.parse_args()

    if args.sample:
        data = json.loads(args.sample.read_text())
    else:
        token = os.environ.get("GH_TOKEN")
        if not token:
            sys.exit("GH_TOKEN is not set")
        data = fetch(args.user, token)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(render(data), encoding="utf-8")
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
