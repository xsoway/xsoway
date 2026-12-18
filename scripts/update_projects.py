#!/usr/bin/env python3
"""Fetch public non-fork repositories and update the Selected Projects table in README.md."""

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

START_MARKER = "<!-- SELECTED_PROJECTS:START -->"
END_MARKER = "<!-- SELECTED_PROJECTS:END -->"


def load_config() -> dict:
    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def fetch_public_repos(username: str, token: str | None = None) -> list[dict]:
    repos: list[dict] = []
    page = 1
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{username}-profile-updater",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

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
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                batch = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"GitHub API error {exc.code}: {body}") from exc

        if not batch:
            break
        repos.extend(batch)
        if len(batch) < 100:
            break
        page += 1

    return repos


def sanitize_cell(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", text).strip()
    return cleaned.replace("|", "\\|")


def build_table(repos: list[dict], notes_map: dict[str, str], top_n: int, exclude: set[str]) -> str:
    filtered = [
        r
        for r in repos
        if not r.get("fork")
        and not r.get("archived")
        and not r.get("private")
        and r.get("name", "").lower() not in exclude
    ]

    # Sort by stars desc, then most recently pushed desc, then name asc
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
        star_cell = f"⭐{stars}" if stars > 0 else "–"

        note = notes_map.get(name) or repo.get("description") or "–"
        note_cell = sanitize_cell(note)
        lines.append(f"| [{name}]({url}) | {star_cell} | {note_cell} |")

    return "\n".join(lines)


def update_readme(table_md: str) -> bool:
    content = README_PATH.read_text(encoding="utf-8")
    pattern = re.compile(
        rf"({re.escape(START_MARKER)}).*?({re.escape(END_MARKER)})",
        flags=re.DOTALL,
    )
    if not pattern.search(content):
        raise RuntimeError(
            f"Could not find markers {START_MARKER} ... {END_MARKER} in {README_PATH}"
        )

    replacement = f"{START_MARKER}\n{table_md}\n{END_MARKER}"
    updated = pattern.sub(lambda _: replacement, content, count=1)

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

    repos = fetch_public_repos(username, token=token)
    table_md = build_table(repos, notes_map=notes_map, top_n=top_n, exclude=exclude)
    changed = update_readme(table_md)

    if changed:
        print(f"Updated {README_PATH.name} with top {top_n} repositories for {username}.")
    else:
        print(f"No changes needed for {README_PATH.name}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
