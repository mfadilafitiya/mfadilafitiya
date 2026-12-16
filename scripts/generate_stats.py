"""Generate a dark-themed GitHub profile stats SVG (radar + top languages + summary)."""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import math
import os
import urllib.error
import urllib.request
from pathlib import Path

LANGUAGE_COLORS: dict[str, str] = {
    "TypeScript": "#a855f7",
    "JavaScript": "#eab308",
    "CSS": "#ec4899",
    "Python": "#3b82f6",
    "HTML": "#ef4444",
    "Java": "#f97316",
    "Go": "#06b6d4",
    "Rust": "#fb923c",
    "C++": "#f43f5e",
    "C": "#64748b",
    "C#": "#22c55e",
    "PHP": "#8b5cf6",
    "Shell": "#10b981",
    "Dart": "#0ea5e9",
    "Kotlin": "#a855f7",
    "Swift": "#f97316",
    "Vue": "#34d399",
}
FALLBACK_COLORS = ["#a855f7", "#eab308", "#ec4899", "#3b82f6", "#ef4444"]


def api_get(url: str, token: str | None) -> dict | list:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "profile-stats-svg-generator",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_github_stats(username: str, token: str | None) -> dict:
    repos: list[dict] = []
    page = 1
    while True:
        batch = api_get(
            f"https://api.github.com/users/{username}/repos?per_page=100&type=owner&page={page}",
            token,
        )
        if not batch:
            break
        repos.extend(batch)
        if len(batch) < 100:
            break
        page += 1

    owned_repos = [r for r in repos if not r.get("fork")]
    repo_count = len(owned_repos)
    stars_count = sum(int(r.get("stargazers_count", 0)) for r in owned_repos)

    lang_bytes: dict[str, int] = {}
    for repo in owned_repos:
        langs_url = repo.get("languages_url")
        if not langs_url:
            continue
        try:
            langs = api_get(langs_url, token)
            for lang, size in langs.items():
                lang_bytes[lang] = lang_bytes.get(lang, 0) + int(size)
        except urllib.error.URLError:
            continue

    pr_count = 0
    try:
        pr_res = api_get(
            f"https://api.github.com/search/issues?q=author:{username}+type:pr",
            token,
        )
        pr_count = int(pr_res.get("total_count", 0))
    except urllib.error.URLError:
        pr_count = 0

    return {
        "languages": lang_bytes,
        "repos": repo_count,
        "prs": pr_count,
        "stars": stars_count,
    }


def polar_point(cx: float, cy: float, radius: float, angle_rad: float) -> tuple[float, float]:
    return (cx + radius * math.cos(angle_rad), cy + radius * math.sin(angle_rad))


def build_radar_svg(top_langs: list[tuple[str, int]], cx: float, cy: float, max_r: float) -> str:
    count = len(top_langs)
    if count < 3:
        # Pad to 5 axes for clean pentagon when fewer than 3 languages exist
        padded = list(top_langs)
        while len(padded) < 5:
            padded.append((f"-", 0))
        axes = padded
    else:
        axes = top_langs

    n = len(axes)
    total_bytes = sum(v for _, v in axes) or 1
    sqrt_vals = [math.sqrt(v / total_bytes) for _, v in axes]
    max_sqrt = max(sqrt_vals) or 1.0

    parts: list[str] = []
    # Concentric grid polygons
    for ring in (0.25, 0.5, 0.75, 1.0):
        pts = []
        for i in range(n):
            angle = -math.pi / 2 + (2 * math.pi * i / n)
            x, y = polar_point(cx, cy, max_r * ring, angle)
            pts.append(f"{x:.1f},{y:.1f}")
        parts.append(
            f'<polygon points="{" ".join(pts)}" fill="none" stroke="#1f2937" stroke-width="1" />'
        )

    # Radial axis lines + labels
    for i, (name, _) in enumerate(axes):
        angle = -math.pi / 2 + (2 * math.pi * i / n)
        x_end, y_end = polar_point(cx, cy, max_r, angle)
        parts.append(
            f'<line x1="{cx:.1f}" y1="{cy:.1f}" x2="{x_end:.1f}" y2="{y_end:.1f}" stroke="#1f2937" stroke-width="1" />'
        )
        lx, ly = polar_point(cx, cy, max_r + 22, angle)
        cos_a = math.cos(angle)
        anchor = "middle" if abs(cos_a) < 0.25 else ("start" if cos_a > 0 else "end")
        parts.append(
            f'<text x="{lx:.1f}" y="{ly + 4:.1f}" fill="#cbd5e1" font-size="11" '
            f'font-family="Segoe UI, Ubuntu, sans-serif" text-anchor="{anchor}">{html.escape(name)}</text>'
        )

    # Data polygon
    if any(v > 0 for _, v in axes):
        data_pts = []
        dots = []
        for i, val in enumerate(sqrt_vals):
            angle = -math.pi / 2 + (2 * math.pi * i / n)
            r = max_r * (0.15 + 0.85 * (val / max_sqrt)) if val > 0 else max_r * 0.08
            x, y = polar_point(cx, cy, r, angle)
            data_pts.append(f"{x:.1f},{y:.1f}")
            dots.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="#2dd4bf" />')
        parts.append(
            f'<polygon points="{" ".join(data_pts)}" fill="#14b8a6" fill-opacity="0.22" '
            f'stroke="#2dd4bf" stroke-width="1.8" />'
        )
        parts.extend(dots)

    return "\n    ".join(parts)


def render_svg(stats: dict, updated_date: str) -> str:
    raw_langs: dict[str, int] = stats.get("languages", {})
    sorted_langs = sorted(raw_langs.items(), key=lambda kv: kv[1], reverse=True)[:5]
    total_top = sum(v for _, v in sorted_langs) or 1

    radar_inner = build_radar_svg(sorted_langs, cx=190, cy=165, max_r=90)

    # Stacked bar & individual language rows
    bar_x = 405
    bar_y = 56
    bar_w = 355
    stacked_segments: list[str] = []
    lang_rows: list[str] = []

    if sorted_langs:
        cur_x = float(bar_x)
        for idx, (name, size) in enumerate(sorted_langs):
            pct = (size / total_top) * 100.0
            color = LANGUAGE_COLORS.get(name, FALLBACK_COLORS[idx % len(FALLBACK_COLORS)])
            seg_w = (size / total_top) * bar_w
            stacked_segments.append(
                f'<rect x="{cur_x:.1f}" y="{bar_y}" width="{max(seg_w, 2.0):.1f}" height="7" '
                f'rx="2" fill="{color}" />'
            )
            cur_x += seg_w

            row_y = 95 + idx * 38
            fill_w = max((pct / 100.0) * bar_w, 4.0)
            lang_rows.append(
                f'<circle cx="{bar_x + 5}" cy="{row_y - 4}" r="4" fill="{color}" />'
                f'<text x="{bar_x + 16}" y="{row_y}" fill="#e2e8f0" font-size="12" '
                f'font-family="Segoe UI, Ubuntu, sans-serif">{html.escape(name)}</text>'
                f'<text x="{bar_x + bar_w}" y="{row_y}" fill="#2dd4bf" font-size="12" '
                f'font-weight="600" text-anchor="end" font-family="Segoe UI, Ubuntu, sans-serif">{pct:.0f}%</text>'
                f'<rect x="{bar_x}" y="{row_y + 8}" width="{bar_w}" height="4" rx="2" fill="#1e293b" />'
                f'<rect x="{bar_x}" y="{row_y + 8}" width="{fill_w:.1f}" height="4" rx="2" fill="{color}" />'
            )
    else:
        lang_rows.append(
            f'<text x="{bar_x}" y="140" fill="#94a3b8" font-size="12" '
            f'font-family="Segoe UI, Ubuntu, sans-serif">Belum ada kode di repositori publik.</text>'
        )

    repos_n = stats.get("repos", 0)
    prs_n = stats.get("prs", 0)
    stars_n = stats.get("stars", 0)

    return f"""<svg width="800" height="400" viewBox="0 0 800 400" fill="none" xmlns="http://www.w3.org/2000/svg">
  <rect width="800" height="400" rx="12" fill="#0d1117" />

  <!-- Left Card: Radar bahasa -->
  <rect x="16" y="16" width="350" height="286" rx="10" fill="#0b0f14" stroke="#30363d" stroke-width="1" />
  <text x="34" y="42" fill="#2dd4bf" font-size="14" font-weight="600" font-family="Segoe UI, Ubuntu, sans-serif">Radar bahasa</text>
  {radar_inner}
  <text x="34" y="286" fill="#94a3b8" font-size="11" font-family="Segoe UI, Ubuntu, sans-serif">Proporsi kode per bahasa, skala akar kuadrat</text>

  <!-- Right Card: Bahasa utama -->
  <rect x="382" y="16" width="402" height="286" rx="10" fill="#0b0f14" stroke="#30363d" stroke-width="1" />
  <text x="405" y="42" fill="#2dd4bf" font-size="14" font-weight="600" font-family="Segoe UI, Ubuntu, sans-serif">Bahasa utama</text>
  {"".join(stacked_segments)}
  {"".join(lang_rows)}
  <text x="405" y="286" fill="#94a3b8" font-size="11" font-family="Segoe UI, Ubuntu, sans-serif">Diperbarui pada {html.escape(updated_date)}</text>

  <!-- Bottom Card: Metrics -->
  <rect x="16" y="314" width="768" height="70" rx="10" fill="#0b0f14" stroke="#30363d" stroke-width="1" />

  <text x="36" y="338" fill="#cbd5e1" font-size="12" font-family="Segoe UI, Ubuntu, sans-serif">Repositori</text>
  <text x="36" y="368" fill="#2dd4bf" font-size="22" font-weight="700" font-family="Segoe UI, Ubuntu, sans-serif">{repos_n}</text>

  <text x="292" y="338" fill="#cbd5e1" font-size="12" font-family="Segoe UI, Ubuntu, sans-serif">Pull request</text>
  <text x="292" y="368" fill="#2dd4bf" font-size="22" font-weight="700" font-family="Segoe UI, Ubuntu, sans-serif">{prs_n}</text>

  <text x="548" y="338" fill="#cbd5e1" font-size="12" font-family="Segoe UI, Ubuntu, sans-serif">Bintang diterima</text>
  <text x="548" y="368" fill="#2dd4bf" font-size="22" font-weight="700" font-family="Segoe UI, Ubuntu, sans-serif">{stars_n}</text>
</svg>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate GitHub profile stats SVG.")
    parser.add_argument("--username", default=os.environ.get("GITHUB_USERNAME", "mfadilafitiya"))
    parser.add_argument("--output", default="assets/stats.svg")
    parser.add_argument("--mock", action="store_true", help="Generate sample SVG offline.")
    args = parser.parse_args()

    if args.mock:
        stats = {
            "languages": {
                "TypeScript": 42000,
                "JavaScript": 31000,
                "CSS": 18000,
                "Python": 12000,
                "HTML": 9000,
            },
            "repos": 3,
            "prs": 0,
            "stars": 0,
        }
    else:
        token = os.environ.get("GITHUB_TOKEN")
        stats = fetch_github_stats(args.username, token)

    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=7))).strftime("%Y-%m-%d")
    svg = render_svg(stats, today)
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(svg, encoding="utf-8")
    print(f"Generated {out_path}")


if __name__ == "__main__":
    main()
