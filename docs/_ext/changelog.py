"""Builds the change history pages from the markdown files in ``changelog/``.

The pages are generated into ``docs/changes/`` when the build starts, so that
directory should not be edited by hand.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHANGELOG_DIR = ROOT / "changelog"
OUTPUT_DIR = Path(__file__).resolve().parents[1] / "changes"

sys.path.insert(0, str(ROOT / "server"))
from base.changelog import FILENAME_RE, parse, version_key  # noqa: E402

INLINE_RE = re.compile(r"(`[^`]+`|\*\*[^*]+\*\*)")


def escape_rst(text):
    return re.sub(r"([\\*_`|])", r"\\\1", text)


def to_rst(text):
    """Converts the `code` and **bold** spans the changelog allows to rst."""
    parts = []
    for part in INLINE_RE.split(text):
        if part.startswith("`") and part.endswith("`") and len(part) > 1:
            parts.append(f"``{part[1:-1]}``")
        elif part.startswith("**") and part.endswith("**") and len(part) > 3:
            parts.append(f"**{escape_rst(part[2:-2])}**")
        else:
            parts.append(escape_rst(part))
    return "".join(parts)


def release_page(release):
    title = f"RFIDing {release.version}"
    lines = [title, "=" * len(title), ""]
    if release.date:
        lines += [f"*Released {release.date.isoformat()}*", ""]
    else:
        lines += ["*Unreleased*", ""]
    if release.intro:
        lines += [to_rst(release.intro), ""]
    for section in release.sections:
        lines += [f"**{escape_rst(section.title)}:**", ""]
        lines += [f"* {to_rst(item)}" for item in section.items]
        lines.append("")
    return "\n".join(lines)


def index_page(versions):
    lines = ["Changelog", "=========", "", ".. toctree::", "    :maxdepth: 1", ""]
    lines += [f"    {version}" for version in versions]
    return "\n".join(lines) + "\n"


def write_if_changed(path, content):
    # Leaving unchanged files alone keeps Sphinx from rebuilding them every time.
    if not path.exists() or path.read_text(encoding="utf-8") != content:
        path.write_text(content, encoding="utf-8")


def generate(app):
    OUTPUT_DIR.mkdir(exist_ok=True)
    files = {}
    for path in CHANGELOG_DIR.iterdir():
        match = FILENAME_RE.match(path.name)
        if match and path.is_file():
            files[match.group(1)] = path
    versions = sorted(files, key=version_key, reverse=True)

    expected = {"index.rst"} | {f"{version}.rst" for version in versions}
    for stale in OUTPUT_DIR.glob("*.rst"):
        if stale.name not in expected:
            stale.unlink()
    for version in versions:
        release = parse(version, files[version].read_text(encoding="utf-8"))
        write_if_changed(OUTPUT_DIR / f"{version}.rst", release_page(release))
    write_if_changed(OUTPUT_DIR / "index.rst", index_page(versions))


def setup(app):
    app.connect("builder-inited", generate)
    return {"parallel_read_safe": True}
