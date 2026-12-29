#!/usr/bin/env python3
"""Generate live, dynamically synced warm-ivory & antique-gold profile SVGs from GitHub API."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from xml.sax.saxutils import escape

USERNAME = os.environ.get("GITHUB_USERNAME", "hatimbenayad")
TOKEN = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
COMMITS_OUT = os.environ.get("COMMITS_OUT", "theme-cream/commits-cream.svg")
CONTRIBS_OUT = os.environ.get("CONTRIBS_OUT", "theme-cream/contributions-cream.svg")
README_PATH = os.environ.get("README_PATH", "README.md")

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    repositories(first: 100, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
      totalCount
      nodes {
        stargazerCount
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
    "NONE": "#EFECE4",
    "FIRST_QUARTILE": "#E5D8BC",
    "SECOND_QUARTILE": "#D4B679",
    "THIRD_QUARTILE": "#B48938",
    "FOURTH_QUARTILE": "#8B631E",
}

BAR_COLORS = ["#1C1915", "#B48938", "#D6B778", "#8E867B", "#DCD4C4"]
MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def api_headers(token: str | None) -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "hatimbenayad-cream-svg-generator",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def fetch_graphql_user(username: str, token: str) -> dict:
    payload = json.dumps({"query": GRAPHQL_QUERY, "variables": {"login": username}}).encode("utf-8")
    headers = api_headers(token)
    headers["Content-Type"] = "application/json"
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    if "errors" in body:
        raise RuntimeError(f"GitHub GraphQL errors: {body['errors']}")
    return body["data"]["user"]


def fetch_external_prs(username: str, token: str | None) -> list[dict]:
    """Fetch public pull requests authored by username on external repositories."""
    q = urllib.parse.quote(f"type:pr author:{username} is:public")
    url = f"https://api.github.com/search/issues?q={q}&sort=updated&order=desc&per_page=100"
    req = urllib.request.Request(url, headers=api_headers(token), method="GET")
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    grouped: dict[str, dict] = {}
    prefix = f"{username.lower()}/"

    for item in data.get("items", []):
        repo_url = item.get("repository_url", "")
        # https://api.github.com/repos/{owner}/{repo}
        parts = repo_url.rstrip("/").split("/")
        if len(parts) < 2:
            continue
        owner, repo = parts[-2], parts[-1]
        full_name = f"{owner}/{repo}"
        if full_name.lower().startswith(prefix):
            continue

        pr_info = item.get("pull_request") or {}
        is_merged = bool(pr_info.get("merged_at"))
        pr_state = item.get("state", "open")
        # Exclude closed-without-merge PRs and trivial docstring-only repos from profile showcase
        if not is_merged and pr_state != "open":
            continue
        if full_name.lower() in {"huerte/algo-solutions"}:
            continue
        num = int(item["number"])
        title = clean_title(item.get("title", ""))
        html_url = item.get("html_url", f"https://github.com/{full_name}/pull/{num}")
        updated_at = item.get("updated_at", "")

        entry = grouped.setdefault(
            full_name,
            {
                "owner": owner,
                "repo": repo,
                "full_name": full_name,
                "has_merged": False,
                "latest_updated": updated_at,
                "prs": [],
            },
        )
        if is_merged:
            entry["has_merged"] = True
        if updated_at > entry["latest_updated"]:
            entry["latest_updated"] = updated_at
        entry["prs"].append(
            {
                "number": num,
                "title": title,
                "merged": is_merged,
                "state": pr_state,
                "url": html_url,
            }
        )

    repos_list = list(grouped.values())
    # Sort each repo's PRs: merged first, then newest PR number
    for r in repos_list:
        r["prs"].sort(key=lambda p: (not p["merged"], -p["number"]))

    # Sort repos: merged repos first or most recently active, keeping merged highlights prominent
    repos_list.sort(key=lambda r: (not r["has_merged"], r["latest_updated"]), reverse=False)
    # Better sort: sort by latest_updated descending while floating merged ones cleanly:
    repos_list.sort(key=lambda r: r["latest_updated"], reverse=True)
    repos_list.sort(key=lambda r: 0 if r["has_merged"] else 1)

    return repos_list


def clean_title(title: str) -> str:
    # Remove conventional commit prefix if overly verbose? Keep crisp and truncate cleanly
    t = re.sub(r"\s*\(#\d+\)\s*$", "", title.strip())
    return t


def truncate(text: str, max_len: int) -> str:
    if len(text) <= max_len:
        return text
    return text[: max_len - 1].rstrip() + "…"


def compute_streaks(weeks: list[dict]) -> tuple[int, int, int]:
    days = [d for w in weeks for d in w["contributionDays"]]
    days.sort(key=lambda d: d["date"])
    active_days = sum(1 for d in days if d["contributionCount"] > 0)

    longest = 0
    run = 0
    for d in days:
        if d["contributionCount"] > 0:
            run += 1
            longest = max(longest, run)
        else:
            run = 0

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
        return [("Python", 100.0)]

    ranked = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)
    if len(ranked) <= 5:
        return [(name, (size / grand_total) * 100.0) for name, size in ranked]

    top4 = ranked[:4]
    other_size = sum(size for _, size in ranked[4:])
    res = [(name, (size / grand_total) * 100.0) for name, size in top4]
    res.append(("Other", (other_size / grand_total) * 100.0))
    return res


def build_commits_svg(user: dict, external_repo_count: int) -> str:
    repos = user["repositories"]
    repo_nodes = repos["nodes"]
    repo_count = repos["totalCount"]
    total_stars = sum(r["stargazerCount"] for r in repo_nodes)

    contrib = user["contributionsCollection"]
    calendar = contrib["contributionCalendar"]
    total_contribs = calendar["totalContributions"]

    all_weeks = calendar["weeks"]
    weeks = all_weeks[-52:] if len(all_weeks) >= 52 else all_weeks
    active_days, longest_streak, current_streak = compute_streaks(weeks)

    languages = compute_languages(repo_nodes)
    today_str = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")

    # 52x7 activity matrix geometry (aligned inside 900px canvas: x=38..862)
    start_x = 38.0
    start_y = 152.0
    cell = 12.2
    gap = 3.7
    step = cell + gap

    # Month labels along top of matrix
    month_labels: list[str] = []
    last_month = None
    last_label_x = -100.0
    for c, week in enumerate(weeks):
        days = week.get("contributionDays", [])
        if not days:
            continue
        first_date = dt.date.fromisoformat(days[0]["date"])
        m = first_date.month
        x = start_x + c * step
        if m != last_month and (x - last_label_x) >= 44.0:
            month_labels.append(
                f'    <text x="{x:.1f}" y="144" class="sans" font-size="9" fill="#9A9183">{MONTH_NAMES[m - 1]}</text>'
            )
            last_month = m
            last_label_x = x

    tiles: list[str] = []
    for c, week in enumerate(weeks):
        x = start_x + c * step
        for r, day in enumerate(week.get("contributionDays", [])):
            y = start_y + r * step
            lvl = day.get("contributionLevel", "NONE")
            fill = LEVEL_COLORS.get(lvl, "#EFECE4")
            if lvl in ("THIRD_QUARTILE", "FOURTH_QUARTILE"):
                delay = round(-(c * 0.05 + r * 0.04), 2)
                anim = (
                    f'<animate attributeName="opacity" values="0.82;1;0.82" '
                    f'dur="3.8s" begin="{delay}s" repeatCount="indefinite" />'
                )
            else:
                anim = ""
            tiles.append(
                f'    <rect x="{x:.1f}" y="{y:.1f}" width="{cell:.1f}" height="{cell:.1f}" rx="2.6" fill="{fill}">{anim}</rect>'
            )

    # Segmented language bar (x=38..862, width=824)
    bar_x = 38.0
    bar_w = 824.0
    bar_rects: list[str] = []
    legend_items: list[str] = []

    cx = bar_x
    lx = 38.0
    for idx, (lang_name, pct) in enumerate(languages):
        color = BAR_COLORS[idx % len(BAR_COLORS)]
        if idx == len(languages) - 1:
            sw = max(0.0, (bar_x + bar_w) - cx)
        else:
            sw = round(bar_w * (pct / 100.0), 1)
        if sw > 0:
            bar_rects.append(f'    <rect x="{cx:.1f}" y="282" width="{sw:.1f}" height="6.5" fill="{color}" />')
        cx += sw

        pct_str = f"{pct:.1f}%"
        legend_items.append(
            f'    <circle cx="{lx + 4:.1f}" cy="306.5" r="3.2" fill="{color}" />\n'
            f'    <text x="{lx + 13:.1f}" y="310" class="sans" font-size="10.5" fill="#47423B">{escape(lang_name)} '
            f'<tspan fill="#9A9183">{escape(pct_str)}</tspan></text>'
        )
        lx += 22.0 + (len(lang_name) + len(pct_str) + 1) * 6.4 + 26.0

    top2 = " &amp; ".join(escape(name) for name, _ in languages[:2])
    kpi_contribs = f"{total_contribs:,}"
    kpi_streak = f"{active_days}d active · {current_streak}d streak"
    kpi_ext = f"{external_repo_count} External Repos"
    kpi_repos_sub = f"{repo_count} public · {total_stars} stars"

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 336" width="900" height="336" role="img" aria-label="Hatim Ben Ayad — Live Commits &amp; History">
  <defs>
    <linearGradient id="cmBg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#FCFBF7" />
      <stop offset="100%" stop-color="#F6F2E8" />
    </linearGradient>
    <clipPath id="langClip">
      <rect x="38" y="282" width="824" height="6.5" rx="3.25" />
    </clipPath>
    <style>
      .sans {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }}
    </style>
  </defs>

  <!-- Floating Pill Tab Above Card -->
  <rect x="1" y="1" width="214" height="27" rx="7" fill="#FAF8F2" stroke="#E2D9C5" stroke-width="1.15" />
  <circle cx="15" cy="14.5" r="3" fill="#B0832D">
    <animate attributeName="opacity" values="0.5;1;0.5" dur="2.4s" repeatCount="indefinite" />
  </circle>
  <text x="27" y="18" class="sans" font-size="9.5" font-weight="600" fill="#7C7366" letter-spacing="2">COMMITS &amp; HISTORY</text>

  <!-- Main Card Frame -->
  <rect x="1" y="38" width="898" height="297" rx="14" fill="url(#cmBg)" stroke="#E3DCCB" stroke-width="1.25" />

  <!-- Top Chrome Strip -->
  <circle cx="26" cy="57" r="3.4" fill="#B0832D" />
  <circle cx="39" cy="57" r="3.4" fill="#CEBF9F" />
  <circle cx="52" cy="57" r="3.4" fill="#E3DAC8" />
  <text x="862" y="60.5" class="sans" font-size="9.5" font-weight="600" fill="#9A9183" text-anchor="end" letter-spacing="1.8">52-WEEK LIVE MATRIX &#183; SYNCED {today_str}</text>
  <line x1="2" y1="75" x2="898" y2="75" stroke="#EAE3D4" stroke-width="1" />

  <!-- 4 Live KPI Columns -->
  <g transform="translate(38, 95)">
    <text x="0" y="0" class="sans" font-size="9" font-weight="600" fill="#9A9183" letter-spacing="1.6">CONTRIBUTIONS (52W)</text>
    <text x="0" y="21" class="sans" font-size="17" font-weight="600" fill="#181613">{escape(kpi_contribs)}</text>
    <text x="0" y="35" class="sans" font-size="9.5" fill="#9A9183">{escape(kpi_streak)}</text>
  </g>
  <line x1="242" y1="86" x2="242" y2="128" stroke="#E0D7C5" stroke-width="1" stroke-dasharray="2 4" />

  <g transform="translate(264, 95)">
    <text x="0" y="0" class="sans" font-size="9" font-weight="600" fill="#9A9183" letter-spacing="1.6">OPEN SOURCE</text>
    <text x="0" y="21" class="sans" font-size="17" font-weight="600" fill="#181613">{escape(kpi_ext)}</text>
    <text x="0" y="35" class="sans" font-size="9.5" fill="#9A9183">{escape(kpi_repos_sub)}</text>
  </g>
  <line x1="466" y1="86" x2="466" y2="128" stroke="#E0D7C5" stroke-width="1" stroke-dasharray="2 4" />

  <g transform="translate(488, 95)">
    <text x="0" y="0" class="sans" font-size="9" font-weight="600" fill="#9A9183" letter-spacing="1.6">PRIMARY STACK</text>
    <text x="0" y="21" class="sans" font-size="17" font-weight="600" fill="#181613">{top2}</text>
    <text x="0" y="35" class="sans" font-size="9.5" fill="#9A9183">AI &#183; Systems &#183; CLI</text>
  </g>
  <line x1="690" y1="86" x2="690" y2="128" stroke="#E0D7C5" stroke-width="1" stroke-dasharray="2 4" />

  <g transform="translate(712, 95)">
    <text x="0" y="0" class="sans" font-size="9" font-weight="600" fill="#9A9183" letter-spacing="1.6">INTENSITY</text>
    <text x="0" y="21" class="sans" font-size="9.5" fill="#9A9183">Less</text>
    <rect x="27" y="12" width="10.5" height="10.5" rx="2.2" fill="#EFECE4" />
    <rect x="41" y="12" width="10.5" height="10.5" rx="2.2" fill="#E5D8BC" />
    <rect x="55" y="12" width="10.5" height="10.5" rx="2.2" fill="#D4B679" />
    <rect x="69" y="12" width="10.5" height="10.5" rx="2.2" fill="#B48938" />
    <rect x="83" y="12" width="10.5" height="10.5" rx="2.2" fill="#8B631E" />
    <text x="99" y="21" class="sans" font-size="9.5" fill="#9A9183">More</text>
    <text x="0" y="35" class="sans" font-size="9.5" fill="#9A9183">best streak {longest_streak}d</text>
  </g>

  <!-- Month Labels -->
  <g>
{chr(10).join(month_labels)}
  </g>

  <!-- Live 52-Week Activity Matrix -->
  <g>
{chr(10).join(tiles)}
  </g>

  <!-- Live Segmented Language Bar -->
  <g clip-path="url(#langClip)">
{chr(10).join(bar_rects)}
  </g>

  <!-- Live Language Legend -->
  <g>
{chr(10).join(legend_items)}
  </g>
</svg>
"""


def format_pr_pill(prs: list[dict]) -> str:
    nums = [f"#{p['number']}" for p in prs]
    if len(nums) <= 3:
        return ", ".join(nums)
    return f"{nums[0]}, {nums[1]}, +{len(nums) - 2}"


def build_contributions_svg(ext_repos: list[dict], username: str) -> str:
    shown = ext_repos[:10]
    row_h = 50
    top_y = 118
    footer_h = 40
    height = max(220, top_y + len(shown) * row_h + footer_h)
    repo_badge = f"{len(ext_repos):02d} REPOSITORIES"

    rows_xml: list[str] = []
    for idx, r in enumerate(shown):
        y = top_y + idx * row_h
        row_bg = "#FFFFFF" if idx % 2 == 0 else "#FAF8F3"
        dot_fill = "#B0832D" if r["has_merged"] else "#D5CBBA"
        repo_label = truncate(r["repo"], 22)
        owner_label = truncate(r["owner"] + "/", 24)
        summary = truncate(r["prs"][0]["title"], 58)
        pill_text = format_pr_pill(r["prs"])

        merged_badge = ""
        if r["has_merged"]:
            merged_badge = (
                '    <rect x="228" y="12" width="52" height="20" rx="10" fill="#F5EFE1" stroke="#DFD3B8" stroke-width="1" />\n'
                '    <text x="254" y="25" class="sans" font-size="8" font-weight="700" fill="#9E7324" text-anchor="middle" letter-spacing="1">MERGED</text>\n'
            )

        rows_xml.append(
            f'  <g transform="translate(26, {y})">\n'
            f'    <rect x="0" y="0" width="848" height="44" rx="8" fill="{row_bg}" stroke="#E7E0D0" stroke-width="1" />\n'
            f'    <circle cx="16" cy="22" r="3" fill="{dot_fill}" />\n'
            f'    <text x="28" y="19" class="sans" font-size="12" font-weight="600" fill="#1C1915">{escape(repo_label)}</text>\n'
            f'    <text x="28" y="33" class="sans" font-size="10" fill="#9A9183">{escape(owner_label)}</text>\n'
            f'{merged_badge}'
            f'    <text x="296" y="25.5" class="sans" font-size="11.5" fill="#47423B">{escape(summary)}</text>\n'
            f'    <rect x="688" y="11" width="144" height="22" rx="11" fill="#F4EFE4" stroke="#E2D9C5" stroke-width="1" />\n'
            f'    <text x="760" y="25" class="sans" font-size="9.5" font-weight="600" fill="#9E7324" text-anchor="middle">{escape(pill_text)}</text>\n'
            f'  </g>'
        )

    footer_y = height - 18

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 {height}" width="900" height="{height}" role="img" aria-label="{escape(username)} — Live Public Contributions">
  <defs>
    <linearGradient id="pcBg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#FCFBF7" />
      <stop offset="100%" stop-color="#F6F2E8" />
    </linearGradient>
    <style>
      .sans {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }}
    </style>
  </defs>

  <!-- Outer Card -->
  <rect x="1" y="1" width="898" height="{height - 2}" rx="14" fill="url(#pcBg)" stroke="#E3DCCB" stroke-width="1.25" />

  <!-- Header -->
  <g transform="translate(26, 20)">
    <rect x="0" y="0" width="34" height="34" rx="9" fill="#FAF7F0" stroke="#DDD3BE" stroke-width="1" />
    <circle cx="12.5" cy="12" r="2.2" fill="none" stroke="#A67C2E" stroke-width="1.5" />
    <circle cx="12.5" cy="22" r="2.2" fill="none" stroke="#A67C2E" stroke-width="1.5" />
    <circle cx="21.5" cy="22" r="2.2" fill="none" stroke="#A67C2E" stroke-width="1.5" />
    <path d="M12.5 14.2v5.6M17.5 12h2a2 2 0 0 1 2 2v5.8" fill="none" stroke="#A67C2E" stroke-width="1.5" stroke-linecap="round" />

    <text x="46" y="16" class="sans" font-size="14.5" font-weight="600" fill="#1C1915" letter-spacing="2.8">PUBLIC CONTRIBUTIONS</text>
    <text x="46" y="31" class="sans" font-size="10" font-weight="500" fill="#8C8375" letter-spacing="1.8">LIVE OPEN-SOURCE PULL REQUESTS &amp; EXTERNAL REPOSITORY FIXES</text>
  </g>

  <!-- Top-Right Pill -->
  <g transform="translate(734, 24)">
    <rect x="0" y="0" width="140" height="26" rx="13" fill="#FDFCF9" stroke="#DFD5C0" stroke-width="1" />
    <circle cx="16" cy="13" r="3" fill="#B0832D" />
    <text x="27" y="16.5" class="sans" font-size="9.5" font-weight="600" fill="#6F675B" letter-spacing="1.5">{escape(repo_badge)}</text>
  </g>

  <circle cx="27" cy="70" r="2" fill="#B0832D" />
  <circle cx="873" cy="70" r="2" fill="#B0832D" />

  <!-- Column Headers -->
  <text x="54" y="102" class="sans" font-size="9.5" font-weight="600" fill="#9A9183" letter-spacing="1.8">REPOSITORY</text>
  <text x="322" y="102" class="sans" font-size="9.5" font-weight="600" fill="#9A9183" letter-spacing="1.8">CONTRIBUTION</text>
  <text x="786" y="102" class="sans" font-size="9.5" font-weight="600" fill="#9A9183" text-anchor="middle" letter-spacing="1.8">PULL REQUESTS</text>

  <!-- Live Repository Rows -->
{chr(10).join(rows_xml)}

  <!-- Footer Legend -->
  <circle cx="38" cy="{footer_y}" r="3" fill="#B0832D" />
  <text x="47" y="{footer_y + 3.5}" class="sans" font-size="10" fill="#8C8375">Merged</text>

  <circle cx="105" cy="{footer_y}" r="3" fill="#D5CBBA" />
  <text x="114" y="{footer_y + 3.5}" class="sans" font-size="10" fill="#8C8375">Submitted / Open</text>

  <text x="874" y="{footer_y + 3.5}" class="sans" font-size="10" fill="#9A9183" text-anchor="end">github.com/{escape(username)}</text>
</svg>
"""


def update_readme_pr_links(readme_path: str, ext_repos: list[dict], username: str) -> None:
    if not os.path.exists(readme_path):
        return
    with open(readme_path, "r", encoding="utf-8") as f:
        content = f.read()

    start_marker = "<!-- DYNAMIC-PR-LINKS:START -->"
    end_marker = "<!-- DYNAMIC-PR-LINKS:END -->"
    if start_marker not in content or end_marker not in content:
        return

    parts = []
    for r in ext_repos[:10]:
        if len(r["prs"]) == 1:
            p = r["prs"][0]
            parts.append(f'<a href="{p["url"]}">{escape(r["full_name"])} #{p["number"]}</a>')
        else:
            q_url = f"https://github.com/{r['full_name']}/pulls?q=is%3Apr+author%3A{username}"
            parts.append(f'<a href="{q_url}">{escape(r["full_name"])} ({len(r["prs"])} PRs)</a>')

    block = f"{start_marker}\n  <p>\n    " + " ·\n    ".join(parts) + f"\n  </p>\n  {end_marker}"
    new_content = re.sub(
        re.escape(start_marker) + r".*?" + re.escape(end_marker),
        block,
        content,
        flags=re.DOTALL,
    )
    if new_content != content:
        with open(readme_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(new_content)


def main() -> int:
    if not TOKEN:
        print("Error: GITHUB_TOKEN or GH_TOKEN environment variable is required.", file=sys.stderr)
        return 1

    try:
        user = fetch_graphql_user(USERNAME, TOKEN)
        ext_repos = fetch_external_prs(USERNAME, TOKEN)
    except urllib.error.HTTPError as exc:
        print(f"GitHub API HTTP error {exc.code}: {exc.read().decode('utf-8', 'replace')}", file=sys.stderr)
        return 1

    os.makedirs(os.path.dirname(COMMITS_OUT) or ".", exist_ok=True)
    os.makedirs(os.path.dirname(CONTRIBS_OUT) or ".", exist_ok=True)

    commits_svg = build_commits_svg(user, len(ext_repos))
    with open(COMMITS_OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(commits_svg)

    contribs_svg = build_contributions_svg(ext_repos, USERNAME)
    with open(CONTRIBS_OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(contribs_svg)

    update_readme_pr_links(README_PATH, ext_repos, USERNAME)
    print(f"Generated live {COMMITS_OUT} and {CONTRIBS_OUT} ({len(ext_repos)} external repos) for @{USERNAME}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
