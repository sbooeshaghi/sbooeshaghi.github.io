"""Render a published impact card from its public, indexed data."""

import json
import sqlite3
from datetime import date
from urllib.parse import urlencode

from flask import render_template
from markupsafe import Markup

from .research_links import link_tools, tool_paths


def date_label(stamp: str) -> str:
    """Use the precision of the verified source date, as on the listing."""
    if len(stamp) == 4:
        return stamp
    if len(stamp) == 7:
        return date.fromisoformat(stamp + "-01").strftime("%B %Y")
    day = date.fromisoformat(stamp)
    return f"{day:%B} {day.day}, {day.year}"


def linked_caption(figure: dict) -> list[tuple[str, str]]:
    """Restore the caption's original inline credit and license links as text/URL pairs."""
    remaining = figure["caption"]
    parts = []
    for link in figure["caption_links"]:
        label = link["title"]
        if not label:
            continue
        before, match, after = remaining.partition(label)
        if match:
            parts.extend([(before, ""), (match, link["url"])])
            remaining = after
    parts.append((remaining, ""))
    return parts


def render_impact_page(database: sqlite3.Connection, selected: sqlite3.Row, origin: str) -> str:
    metadata = json.loads(selected["properties"])
    works = metadata["related_works"]
    images = []
    for figure in metadata["figures"]:
        image = {"@type": "ImageObject", "contentUrl": origin + figure["url"],
                 "caption": figure["caption"], "isBasedOn": figure["source_url"]}
        for link in figure["caption_links"]:
            if link["url"].startswith("https://creativecommons.org/licenses/"):
                image["license"] = link["url"]
        images.append(image)
    # The source's citation may point to a particular preprint version. Keep it
    # alongside (not in place of) the accepted Work's canonical first-party URL.
    placeholders = ",".join("?" for _ in works)
    work_paths = dict(
        database.execute(
            f"SELECT object_id, path FROM routes "
            f"WHERE route_kind = 'work' AND object_id IN ({placeholders})",
            [work["id"] for work in works],
        )
    )
    return render_template(
        "impact_detail.html",
        title=selected["label"],
        description=selected["description"],
        linked_description=Markup(link_tools(selected["description"])),
        mentions=[{"@id": origin + url} for url in tool_paths(selected["description"])],
        about=[{"@id": origin + work_paths[w["id"]]} for w in works],
        date=metadata["date"], date_label=date_label,
        documented=metadata.get("documented"), updated=metadata.get("updated"),
        sources=metadata["sources"],
        images=images,
        figures=[
            {**figure, "caption_parts": linked_caption(figure)} for figure in metadata["figures"]
        ],
        works=[{**work, "path": work_paths[work["id"]]} for work in works],
        canonical=origin + selected["path"],
        fetch_url=origin + "/api/fetch?" + urlencode({"id": selected["id"]}),
    )
