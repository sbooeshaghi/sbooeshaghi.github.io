"""Link only unambiguous, reviewed tool names. A mention is not an adoption."""
import re
from html import escape


PROFILE = "/author/a-sina-booeshaghi"
TOOL = re.compile(
    r"(?<![\w-])(seqcheck|seqspec|seqgen|ffq|concordex|kb-python|kITE|Poseidon|Colosseum|"
    r"kallisto|bustools|PFlog|scclrR?|snATAK|qcbc|Voyager)(?![\w-])", re.I)


def tool_path(label):
    slug = label.lower()
    return "/software/" + ("scclr" if slug in {"pflog", "scclrr"} else slug)


def tool_paths(text):
    return list(dict.fromkeys(tool_path(m[0]) for m in TOOL.finditer(text)))


def link_tools(text, *, formatted=False):
    """Plain catalog text is always escaped. Only the staged Impact list already has markup."""
    seen = set()

    def link(match):
        label = match[0]
        path = tool_path(label)
        if path in seen:
            return label
        seen.add(path)
        return f'<a class="tool-mention" href="{path}">{label}</a>'

    if not formatted:
        return TOOL.sub(link, escape(text))
    # Preserve existing emphasis. Never rewrite attributes or nest links.
    parts = re.split(r"(<a\b[^>]*>.*?</a>|<[^>]+>)", text, flags=re.S | re.I)
    return "".join(part if i % 2 else TOOL.sub(link, part) for i, part in enumerate(parts))
