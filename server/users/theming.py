
THEME_COLOR_SLUGS = {
    "default": "blue",
    "purple": "purple",
    "red": "red",
    "orange": "orange",
    "yellow": "yellow",
    "green": "green",
    "pink": "pink",
    "teal": "teal",
    "cyan": "cyan",
}

# The palette itself lives in static_src/css/main.css; these declarations only
# reference its variables so a value changed there applies here as well.
THEME_ACCENT_SLUGS = set(THEME_COLOR_SLUGS.values())


def theme_color_slug(color):
    return THEME_COLOR_SLUGS.get(color, color)


def theme_name(color, mode):
    return f"{theme_color_slug(color)}-{mode}"


def theme_css_declarations(color, mode):
    slug = theme_color_slug(color)
    if slug not in THEME_ACCENT_SLUGS:
        slug = "blue"
    declarations = [f"color-scheme: {mode};"]
    for name in ("base-100", "base-200", "base-300", "base-content", "neutral", "neutral-content"):
        declarations.append(f"--color-{name}: var(--{mode}-{name});")
    for name in ("primary", "accent"):
        declarations.append(f"--color-{name}: var(--accent-{slug});")
        declarations.append(f"--color-{name}-content: var(--accent-{slug}-content);")
    return declarations
