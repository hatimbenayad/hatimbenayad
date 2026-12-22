#!/usr/bin/env python3
"""Generate a live GitHub telemetry SVG matching the dark-navy profile theme."""

from __future__ import annotations

import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.request
from xml.sax.saxutils import escape

USERNAME = os.environ.get("GITHUB_USERNAME", "hatimbenayad")
TOKEN = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
OUTPUT_PATH = os.environ.get("OUTPUT_PATH", "telemetry.svg")

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    repositories(first: 100, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
      totalCount
      nodes {
        stargazerCount
        forkCount
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges {
            size
            node {
              name
            }
          }
        }
      }
    }
    followers {
      totalCount
    }
    contributionsCollection {
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
            contributionLevel
          }
        }
      }
    }
  }
}
"""

LEVEL_COLORS = {
    "NONE": "#0B192C",
    "FIRST_QUARTILE": "#123052",
    "SECOND_QUARTILE": "#1B4E82",
    "THIRD_QUARTILE": "#0284C7",
    "FOURTH_QUARTILE": "#38BDF8",
}

PULSING_LEVELS = {"SECOND_QUARTILE", "THIRD_QUARTILE", "FOURTH_QUARTILE"}
BAR_COLORS = ["#F8FAFC", "#94A3B8", "#38BDF8", "#0284C7", "#1B4E82"]
MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def fetch_github_data(username: str, token: str) -> dict:
    payload = json.dumps({"query": GRAPHQL_QUERY, "variables": {"login": username}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "hatimbenayad-telemetry-generator",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    if "errors" in body:
        raise RuntimeError(f"GitHub GraphQL errors: {body['errors']}")
    return body["data"]["user"]


def compute_streaks(weeks: list[dict]) -> tuple[int, int, int]:
    days = [d for w in weeks for d in w["contributionDays"]]
    days.sort(key=lambda d: d["date"])
    active_days = sum(1 for d in days if d["contributionCount"] > 0)

    longest = 0
    current_run = 0
    for d in days:
        if d["contributionCount"] > 0:
            current_run += 1
            longest = max(longest, current_run)
        else:
            current_run = 0

    # Current streak up to today (allow today to be 0 if yesterday was active)
    current = 0
    idx = len(days) - 1
    if idx >= 0 and days[idx]["contributionCount"] == 0:
        idx -= 1
    while idx >= 0 and days[idx]["contributionCount"] > 0:
        current += 1
        idx -= 1

    return active_days, longest, current


def compute_languages(repo_nodes: list[dict]) -> list[tuple[str, float]]:
    totals: dict[str, int] = {}
    for repo in repo_nodes:
        for edge in repo.get("languages", {}).get("edges", []):
            name = edge["node"]["name"]
            totals[name] = totals.get(name, 0) + int(edge["size"])

    grand_total = sum(totals.values())
    if grand_total == 0:
        return [("None", 100.0)]

    ranked = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)
    if len(ranked) <= 5:
        return [(name, (size / grand_total) * 100.0) for name, size in ranked]

    top4 = ranked[:4]
    other_size = sum(size for _, size in ranked[4:])
    result = [(name, (size / grand_total) * 100.0) for name, size in top4]
    result.append(("Other", (other_size / grand_total) * 100.0))
    return result


def build_svg(user: dict, username: str) -> str:
    repos = user["repositories"]
    repo_nodes = repos["nodes"]
    repo_count = repos["totalCount"]
    total_stars = sum(r["stargazerCount"] for r in repo_nodes)
    followers = user["followers"]["totalCount"]

    contrib = user["contributionsCollection"]
    commits = contrib["totalCommitContributions"]
    prs = contrib["totalPullRequestContributions"]
    issues = contrib["totalIssueContributions"]
    calendar = contrib["contributionCalendar"]
    total_contribs = calendar["totalContributions"]

    all_weeks = calendar["weeks"]
    weeks = all_weeks[-52:] if len(all_weeks) >= 52 else all_weeks
    active_days, longest_streak, current_streak = compute_streaks(weeks)

    languages = compute_languages(repo_nodes)
    top_lang_name, top_lang_pct = languages[0]

    today_str = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")

    # Contribution matrix geometry (52 cols x 7 rows)
    start_x = 64.0
    col_step = 20.5
    start_y = 236.0
    row_step = 18.0

    # Month labels placed at first week where month changes
    month_labels: list[str] = []
    last_month = None
    last_label_x = -100.0
    for col_idx, week in enumerate(weeks):
        days = week["contributionDays"]
        if not days:
            continue
        first_date = dt.date.fromisoformat(days[0]["date"])
        month = first_date.month
        x = start_x + col_idx * col_step
        if month != last_month and (x - last_label_x) >= 52.0:
            month_labels.append(
                f'    <text x="{x:.1f}" y="227" class="mono" font-size="11" fill="#64748B">{MONTH_NAMES[month - 1]}</text>'
            )
            last_month = month
            last_label_x = x

    # Contribution tiles
    tiles: list[str] = []
    for col_idx, week in enumerate(weeks):
        x = start_x + col_idx * col_step
        for row_idx, day in enumerate(week["contributionDays"]):
            y = start_y + row_idx * row_step
            level = day.get("contributionLevel", "NONE")
            color = LEVEL_COLORS.get(level, "#0B192C")
            if level in PULSING_LEVELS:
                delay = round(-(col_idx * 0.06 + row_idx * 0.04), 2)
                anim = (
                    f'<animate attributeName="opacity" values="0.72;1;0.72" '
                    f'dur="3.6s" begin="{delay}s" repeatCount="indefinite" />'
                )
            else:
                anim = ""
            tiles.append(
                f'    <rect x="{x:.1f}" y="{y:.1f}" width="14" height="14" rx="2.5" fill="{color}">{anim}</rect>'
            )

    # Language mix bar (width 1072, x=64..1136)
    bar_x = 64.0
    bar_total_w = 1072.0
    bar_rects: list[str] = []
    legend_items: list[str] = []

    cursor_x = bar_x
    legend_x = 70.0
    for idx, (lang_name, pct) in enumerate(languages):
        color = BAR_COLORS[idx % len(BAR_COLORS)]
        if idx == len(languages) - 1:
            seg_w = max(0.0, (bar_x + bar_total_w) - cursor_x)
        else:
            seg_w = round(bar_total_w * (pct / 100.0), 1)
        if seg_w > 0:
            bar_rects.append(
                f'    <rect x="{cursor_x:.1f}" y="396" width="{seg_w:.1f}" height="10" fill="{color}" />'
            )
        cursor_x += seg_w

        label = f"{lang_name} {pct:.1f}%"
        legend_items.append(
            f'    <circle cx="{legend_x:.1f}" cy="428" r="4.5" fill="{color}" />\n'
            f'    <text x="{legend_x + 12:.1f}" y="432">{escape(label)}</text>'
        )
        # Approximate monospace character width (~7.2px at font-size 11.5) + padding
        legend_x += 12.0 + len(label) * 7.4 + 34.0

    # Format KPI strings
    kpi1_val = f"{total_contribs:,}"
    kpi1_sub = f"{commits} commits · {prs} PRs · {issues} issues"
    kpi2_val = f"{repo_count}"
    kpi2_sub = f"{total_stars} stars · {followers} followers"
    kpi3_val = f"{active_days}d"
    kpi3_sub = f"streak {current_streak}d · best {longest_streak}d"
    kpi4_val = top_lang_name
    kpi4_sub = f"{top_lang_pct:.1f}% of public code"

    # Slightly smaller font if top language name is long (e.g. TypeScript / JavaScript)
    kpi4_font_size = "32" if len(kpi4_val) >= 9 else "38"

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 470" width="1200" height="470" role="img" aria-label="{escape(username)} — Live GitHub Telemetry">
  <defs>
    <linearGradient id="cardBg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#040C18" />
      <stop offset="60%" stop-color="#071529" />
      <stop offset="100%" stop-color="#040E1D" />
    </linearGradient>
    <clipPath id="stackBarClip">
      <rect x="64" y="396" width="1072" height="10" rx="5" />
    </clipPath>
    <style>
      .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", monospace; }}
      .sans {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }}
    </style>
  </defs>

  <!-- Pill Tag Above Card -->
  <rect x="24" y="8" width="286" height="32" rx="6" fill="#0A192F" stroke="#1E3A5F" stroke-width="1" />
  <text x="38" y="29" class="mono" font-size="13.5" font-weight="700" fill="#E2E8F0" letter-spacing="1.4">// LIVE TELEMETRY · GITHUB</text>

  <!-- Main Card Frame -->
  <rect x="24" y="54" width="1152" height="398" rx="14" fill="url(#cardBg)" stroke="#1E3A5F" stroke-width="1.5" />

  <!-- Top Bar -->
  <circle cx="56" cy="82" r="5" fill="#38BDF8" />
  <circle cx="74" cy="82" r="5" fill="#0284C7" />
  <circle cx="92" cy="82" r="5" fill="#1E3A5F" />
  <text x="114" y="87" class="mono" font-size="12.5" fill="#94A3B8" letter-spacing="1.6">// LIVE GITHUB TELEMETRY · @{escape(username)}</text>
  <text x="1144" y="87" class="mono" font-size="12" fill="#64748B" text-anchor="end" letter-spacing="1.4">SYNCED {today_str} UTC</text>
  <line x1="24" y1="108" x2="1176" y2="108" stroke="#132944" stroke-width="1" />

  <!-- 4 Live KPI Columns -->
  <g>
    <text x="64" y="150" class="sans" font-size="38" font-weight="800" fill="#38BDF8">{escape(kpi1_val)}</text>
    <text x="64" y="170" class="mono" font-size="11.5" fill="#E2E8F0" letter-spacing="1.2">CONTRIBUTIONS (52W)</text>
    <text x="64" y="186" class="mono" font-size="11" fill="#64748B">{escape(kpi1_sub)}</text>
  </g>
  <line x1="335" y1="122" x2="335" y2="190" stroke="#1E3A5F" stroke-dasharray="2 4" />

  <g>
    <text x="368" y="150" class="sans" font-size="38" font-weight="800" fill="#F8FAFC">{escape(kpi2_val)}</text>
    <text x="368" y="170" class="mono" font-size="11.5" fill="#E2E8F0" letter-spacing="1.2">PUBLIC REPOS</text>
    <text x="368" y="186" class="mono" font-size="11" fill="#64748B">{escape(kpi2_sub)}</text>
  </g>
  <line x1="620" y1="122" x2="620" y2="190" stroke="#1E3A5F" stroke-dasharray="2 4" />

  <g>
    <text x="654" y="150" class="sans" font-size="38" font-weight="800" fill="#F8FAFC">{escape(kpi3_val)}</text>
    <text x="654" y="170" class="mono" font-size="11.5" fill="#E2E8F0" letter-spacing="1.2">ACTIVE DAYS</text>
    <text x="654" y="186" class="mono" font-size="11" fill="#64748B">{escape(kpi3_sub)}</text>
  </g>
  <line x1="895" y1="122" x2="895" y2="190" stroke="#1E3A5F" stroke-dasharray="2 4" />

  <g>
    <text x="928" y="150" class="sans" font-size="{kpi4_font_size}" font-weight="800" fill="#7DD3FC">{escape(kpi4_val)}</text>
    <text x="928" y="170" class="mono" font-size="11.5" fill="#E2E8F0" letter-spacing="1.2">TOP LANGUAGE</text>
    <text x="928" y="186" class="mono" font-size="11" fill="#64748B">{escape(kpi4_sub)}</text>
  </g>

  <!-- Contribution Matrix Header -->
  <text x="64" y="210" class="mono" font-size="11" fill="#94A3B8" letter-spacing="1.4">CONTRIBUTION MATRIX · LAST 52 WEEKS</text>
  <text x="1012" y="210" class="mono" font-size="10.5" fill="#64748B" letter-spacing="1.2">LESS</text>
  <rect x="1050" y="200" width="11" height="11" rx="2" fill="#0B192C" />
  <rect x="1065" y="200" width="11" height="11" rx="2" fill="#123052" />
  <rect x="1080" y="200" width="11" height="11" rx="2" fill="#1B4E82" />
  <rect x="1095" y="200" width="11" height="11" rx="2" fill="#0284C7" />
  <rect x="1110" y="200" width="11" height="11" rx="2" fill="#38BDF8" />
  <text x="1128" y="210" class="mono" font-size="10.5" fill="#64748B" letter-spacing="1.2">MORE</text>

  <!-- Month Labels -->
{chr(10).join(month_labels)}

  <!-- 52-Week Contribution Matrix -->
  <g>
{chr(10).join(tiles)}
  </g>

  <!-- Language Mix Bar -->
  <text x="64" y="384" class="mono" font-size="11.5" fill="#94A3B8" letter-spacing="1.4">LANGUAGE MIX · PUBLIC REPOSITORIES</text>
  <rect x="64" y="396" width="1072" height="10" rx="5" fill="#0B192C" />
  <g clip-path="url(#stackBarClip)">
{chr(10).join(bar_rects)}
  </g>

  <!-- Legend -->
  <g class="mono" font-size="11.5" fill="#CBD5E1">
{chr(10).join(legend_items)}
  </g>
</svg>
"""


def main() -> int:
    if not TOKEN:
        print("Error: GITHUB_TOKEN or GH_TOKEN environment variable is required.", file=sys.stderr)
        return 1
    try:
        user = fetch_github_data(USERNAME, TOKEN)
    except urllib.error.HTTPError as exc:
        print(f"GitHub API HTTP error {exc.code}: {exc.read().decode('utf-8', 'replace')}", file=sys.stderr)
        return 1
    svg = build_svg(user, USERNAME)
    with open(OUTPUT_PATH, "w", encoding="utf-8", newline="\n") as f:
        f.write(svg)
    print(f"Generated {OUTPUT_PATH} for @{USERNAME}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
