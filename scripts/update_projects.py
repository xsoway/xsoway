#!/usr/bin/env python3
"""Fetch public GitHub profile stats and non-fork repositories to update README.md."""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT_DIR / "scripts" / "project_notes.json"
README_PATH = ROOT_DIR / "README.md"

PROJECTS_START = "<!-- SELECTED_PROJECTS:START -->"
PROJECTS_END = "<!-- SELECTED_PROJECTS:END -->"
STATS_START = "<!-- GITHUB_STATS:START -->"
STATS_END = "<!-- GITHUB_STATS:END -->"

MAX_NOTE_LEN = 90


def load_config() -> dict:
    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def api_headers(username: str, token: str | None = None) -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{username}-profile-updater",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def api_get_json(url: str, headers: dict[str, str]) -> dict | list:
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub API error {exc.code}: {body}") from exc


def fetch_user_profile(username: str, token: str | None = None) -> dict:
    url = f"https://api.github.com/users/{urllib.parse.quote(username)}"
    data = api_get_json(url, api_headers(username, token))
    if not isinstance(data, dict):
        raise RuntimeError("Unexpected user profile payload")
    return data


def fetch_public_repos(username: str, token: str | None = None) -> list[dict]:
    repos: list[dict] = []
    page = 1
    headers = api_headers(username, token)

    while True:
        query = urllib.parse.urlencode(
            {
                "type": "owner",
                "sort": "updated",
                "direction": "desc",
                "per_page": 100,
                "page": page,
            }
        )
        url = f"https://api.github.com/users/{urllib.parse.quote(username)}/repos?{query}"
        batch = api_get_json(url, headers)
        if not isinstance(batch, list) or not batch:
            break
        repos.extend(batch)
        if len(batch) < 100:
            break
        page += 1

    return repos


def sanitize_cell(text: str, max_len: int = MAX_NOTE_LEN) -> str:
    cleaned = re.sub(r"\s+", " ", text).strip()
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 1].rstrip() + "…"
    return cleaned.replace("|", "\\|")


def build_projects_table(
    repos: list[dict], notes_map: dict[str, str], top_n: int, exclude: set[str]
) -> str:
    filtered = [
        r
        for r in repos
        if not r.get("fork")
        and not r.get("archived")
        and not r.get("private")
        and r.get("name", "").lower() not in exclude
    ]

    filtered.sort(
        key=lambda r: (
            -int(r.get("stargazers_count") or 0),
            -(int(re.sub(r"\D", "", r.get("pushed_at") or "0") or 0)),
            (r.get("name") or "").lower(),
        )
    )

    selected = filtered[:top_n]
    lines = [
        "<!-- 按 GitHub Star 数自动排序，由 GitHub Actions 定时更新 -->",
        "| Project | Stars | Notes |",
        "| :--- | :---: | :--- |",
    ]

    for repo in selected:
        name = repo["name"]
        url = repo["html_url"]
        stars = int(repo.get("stargazers_count") or 0)
        star_cell = f"⭐ {stars}" if stars > 0 else "–"

        custom_note = notes_map.get(name)
        raw_note = custom_note if custom_note else (repo.get("description") or "–")
        note_cell = sanitize_cell(raw_note, max_len=120 if custom_note else MAX_NOTE_LEN)
        lines.append(f"| [**{name}**]({url}) | {star_cell} | {note_cell} |")

    return "\n".join(lines)


def build_stats_block(profile: dict, repos: list[dict]) -> str:
    public_repos = int(profile.get("public_repos") or len(repos))
    followers = int(profile.get("followers") or 0)
    total_stars = sum(int(r.get("stargazers_count") or 0) for r in repos if not r.get("private"))

    return "\n".join(
        [
            '<p align="center">',
            f'  <img src="https://img.shields.io/badge/Public_Repos-{public_repos}-2F6F5E?style=flat-square&labelColor=181717" alt="Public Repos: {public_repos}" />',
            f'  <img src="https://img.shields.io/badge/Total_Stars-{total_stars}-2F6F5E?style=flat-square&labelColor=181717" alt="Total Stars: {total_stars}" />',
            f'  <img src="https://img.shields.io/badge/Followers-{followers}-2F6F5E?style=flat-square&labelColor=181717" alt="Followers: {followers}" />',
            "</p>",
        ]
    )


def replace_section(content: str, start_marker: str, end_marker: str, body: str) -> str:
    pattern = re.compile(
        rf"({re.escape(start_marker)}).*?({re.escape(end_marker)})",
        flags=re.DOTALL,
    )
    if not pattern.search(content):
        return content
    replacement = f"{start_marker}\n{body}\n{end_marker}"
    return pattern.sub(lambda _: replacement, content, count=1)


def update_readme(projects_md: str, stats_md: str) -> bool:
    content = README_PATH.read_text(encoding="utf-8")
    if PROJECTS_START not in content or PROJECTS_END not in content:
        raise RuntimeError(
            f"Could not find markers {PROJECTS_START} ... {PROJECTS_END} in {README_PATH}"
        )

    updated = replace_section(content, PROJECTS_START, PROJECTS_END, projects_md)
    updated = replace_section(updated, STATS_START, STATS_END, stats_md)

    if updated == content:
        return False

    README_PATH.write_text(updated, encoding="utf-8")
    return True


def main() -> int:
    config = load_config()
    username = os.environ.get("GITHUB_USERNAME") or config.get("username", "xsoway")
    top_n = int(os.environ.get("TOP_N") or config.get("top_n", 12))
    exclude = {name.lower() for name in config.get("exclude", [username])}
    notes_map = config.get("notes", {})
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")

    profile = fetch_user_profile(username, token=token)
    repos = fetch_public_repos(username, token=token)
    projects_md = build_projects_table(repos, notes_map=notes_map, top_n=top_n, exclude=exclude)
    stats_md = build_stats_block(profile, repos)
    changed = update_readme(projects_md, stats_md)

    if changed:
        print(f"Updated {README_PATH.name} with live stats and top {top_n} repositories for {username}.")
    else:
        print(f"No changes needed for {README_PATH.name}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
