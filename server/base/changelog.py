import datetime
import re
from dataclasses import dataclass, field

from django.conf import settings
from django.utils.html import escape
from django.utils.safestring import mark_safe

VERSION_PATTERN = r"[0-9][0-9A-Za-z.\-]*"
FILENAME_RE = re.compile(rf"^({VERSION_PATTERN})\.md$")
SECTION_STYLES = {"features": "success", "fixes": "error", "changes": "info"}


@dataclass
class Section:
    title: str
    items: list = field(default_factory=list)

    @property
    def style(self):
        return SECTION_STYLES.get(self.title.lower(), "neutral")

    @property
    def html_items(self):
        return [render_inline(item) for item in self.items]


@dataclass
class Release:
    version: str
    date: datetime.date | None = None
    intro: str = ""
    sections: list = field(default_factory=list)

    @property
    def intro_html(self):
        return render_inline(self.intro)


def render_inline(text):
    """Escapes the text and turns `code` and **bold** spans into html."""
    html = escape(text)
    html = re.sub(r"`([^`]+)`", r"<code>\1</code>", html)
    html = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", html)
    return mark_safe(html)


def parse(version, text):
    release = Release(version=version)
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        end = next((i for i, line in enumerate(lines[1:], 1) if line.strip() == "---"), None)
        if end is not None:
            for line in lines[1:end]:
                key, _, value = line.partition(":")
                if key.strip() == "date" and value.strip():
                    release.date = datetime.date.fromisoformat(value.strip())
            lines = lines[end + 1:]

    intro = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("## "):
            release.sections.append(Section(title=stripped[3:].strip()))
        elif stripped.startswith(("- ", "* ")) and release.sections:
            release.sections[-1].items.append(stripped[2:].strip())
        elif stripped and release.sections and release.sections[-1].items and line[:1].isspace():
            # Indented lines continue the previous item.
            items = release.sections[-1].items
            items[-1] = f"{items[-1]} {stripped}"
        elif stripped and not release.sections:
            intro.append(stripped)
    release.intro = " ".join(intro)
    release.sections = [section for section in release.sections if section.items]
    return release


def version_key(version):
    # Pre-releases (1.0-beta1) sort before the release they lead up to (1.0).
    number, _, prerelease = version.partition("-")
    parts = tuple(int(part) for part in re.findall(r"\d+", number))
    return parts, prerelease == "", prerelease


def changelog_files():
    directory = settings.CHANGELOG_DIR
    if not directory.is_dir():
        return {}
    files = {}
    for path in directory.iterdir():
        match = FILENAME_RE.match(path.name)
        if match and path.is_file():
            files[match.group(1)] = path
    return files


def load_releases():
    """All releases, newest first."""
    files = changelog_files()
    return [
        parse(version, files[version].read_text(encoding="utf-8"))
        for version in sorted(files, key=version_key, reverse=True)
    ]


def load_release(version):
    path = changelog_files().get(version)
    if path is None:
        return None
    return parse(version, path.read_text(encoding="utf-8"))
