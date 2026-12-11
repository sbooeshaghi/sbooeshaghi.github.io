"""Share the homepage masthead between staged HTML and server-rendered pages."""

from functools import lru_cache
from pathlib import Path
import re


@lru_cache(maxsize=4)
def _header(root: Path) -> str:
    match = re.search(r'<header class="site-header">.*?</header>',
                      (root / "index.html").read_text(), re.S)
    return match[0] if match else ""


def site_header(root: Path, path: str) -> str:
    header = _header(root)
    sections = {
        "work": "publications", "works": "publications", "publication": "publications",
        "author": "publications", "claim": "publications", "result": "publications",
        "source": "publications", "software": "questions", "tools.html": "questions",
        "question": "questions", "impact": "impact", "posts": "blog",
    }
    first = path.strip("/").split("/", 1)[0]
    section = sections.get(first, first.removesuffix(".html"))
    if section in {"publications", "questions", "impact", "blog", "links"}:
        href = f'href="/{section}.html"'
        current = "page" if path == f"/{section}.html" else "location"
        return header.replace(href, f'{href} aria-current="{current}"', 1)
    return header
