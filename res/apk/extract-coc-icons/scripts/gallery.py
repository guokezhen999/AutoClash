"""Build a local, searchable page without requiring an HTTP server."""

from html import escape
from pathlib import Path
from string import Template
from urllib.parse import quote


def write_preview(folder, manifest):
    groups = {}
    missing = 0
    for item in manifest["items"]:
        name = escape(item["name"])
        zh = escape(item["zh"])
        path = quote(item["file"])
        size = f'{item["width"]} × {item["height"]}'
        absent = item.get("present_in_project") is False
        missing += absent
        dot = "<i></i>" if absent else ""
        groups.setdefault(item["category"], []).append(
            f'<a href="{path}" title="{name} · {size}" data-missing="{int(absent)}">{dot}'
            f'<img src="{path}" alt="{zh}"><b>{zh}</b><small>{name}</small></a>'
        )

    sections = []
    for group, cards in groups.items():
        title = escape(group)
        sections.append(
            f'<section data-group="{title}"><h2>{title}<small>{len(cards)}</small></h2><div>'
        )
        sections.extend(cards)
        sections.append("</div></section>")
    template = Template(Path(__file__).with_name("preview.html").read_text(encoding="utf-8"))
    html = template.substitute(
        apk=escape(manifest["apk"]),
        version=escape(manifest["asset_version"]),
        missing=missing,
        total=len(manifest["items"]),
        options="".join(f"<option>{escape(group)}</option>" for group in groups),
        sections="\n".join(sections),
    )
    (folder / "index.html").write_text(html, encoding="utf-8")
