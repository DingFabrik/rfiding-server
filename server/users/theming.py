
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


def theme_color_slug(color):
    # Unknown values fall back too: the result is written into the page unescaped.
    return THEME_COLOR_SLUGS.get(color, "blue")


def theme_name(color, mode):
    return f"{theme_color_slug(color)}-{mode}"


def theme_css_declarations(color, mode):
    # The palette itself lives in static_src/css/main.css; these declarations only
    # reference its variables so a value changed there applies here as well.
    slug = theme_color_slug(color)
    declarations = [f"color-scheme: {mode};"]
    for name in ("base-100", "base-200", "base-300", "base-content", "neutral", "neutral-content"):
        declarations.append(f"--color-{name}: var(--{mode}-{name});")
    for name in ("primary", "accent"):
        declarations.append(f"--color-{name}: var(--accent-{slug});")
        declarations.append(f"--color-{name}-content: var(--accent-{slug}-content);")
    return declarations
