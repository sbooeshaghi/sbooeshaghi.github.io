#!/usr/bin/env python3
"""Stage only public website assets for the production image."""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path


ROOT_FILES = [
    "404.html",
    "blog.html",
    "impact.html",
    "impact.js",
    "index.html",
    "links.html",
    "llms.txt",
    "object-page.js",
    "object.html",
    "publications.html",
    "robots.txt",
    "script.js",
    "styles.css",
    "work-relations.js",
]
PUBLIC_DIRECTORIES = ["img", "posts", "tools", "works"]
PUBLIC_DATABASE_FILES = [
    "cited-by.json",
    "links.json",
    "publication-authors.json",
    "publications.json",
    "quotes.json",
    "work-figures.json",
]


def copy_site(source: Path, destination: Path) -> None:
    source = source.resolve()
    destination = destination.resolve()
    if destination == source or destination == Path(destination.anchor):
        raise ValueError(f"Unsafe staging destination: {destination}")

    temporary = destination.with_name(f".{destination.name}.tmp")
    backup = destination.with_name(f".{destination.name}.previous")
    for scratch in (temporary, backup):
        if scratch.exists():
            shutil.rmtree(scratch)
    temporary.mkdir(parents=True)

    try:
        for name in ROOT_FILES:
            shutil.copy2(source / name, temporary / name)
        for name in PUBLIC_DIRECTORIES:
            ignore = shutil.ignore_patterns("*.md") if name == "posts" else None
            shutil.copytree(source / name, temporary / name, ignore=ignore)
        database_directory = temporary / "db"
        database_directory.mkdir()
        for name in PUBLIC_DATABASE_FILES:
            shutil.copy2(source / "db" / name, database_directory / name)

        if destination.exists():
            destination.replace(backup)
        try:
            temporary.replace(destination)
        except BaseException:
            if backup.exists():
                backup.replace(destination)
            raise
        if backup.exists():
            shutil.rmtree(backup)
    except BaseException:
        if temporary.exists():
            shutil.rmtree(temporary)
        raise


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=Path("."))
    parser.add_argument("--output", type=Path, default=Path("build/site"))
    args = parser.parse_args()
    copy_site(args.source.resolve(), args.output.resolve())
    print(f"Staged public website assets in {args.output}.")


if __name__ == "__main__":
    main()
