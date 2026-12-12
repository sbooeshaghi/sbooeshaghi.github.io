"""Link only unambiguous, reviewed tool names. A mention is not an adoption."""
import re
from html import escape


PROFILE = "/author/a-sina-booeshaghi"
TOOL = re.compile(r"(?<![\w-])(seqcheck|seqspec|seqgen|ffq|concordex|kb-python|kITE|Poseidon|Colosseum)\b", re.I)


def tool_paths(text):
    return list(dict.fromkeys("/software/" + m[0].lower() for m in TOOL.finditer(text)))


def link_tools(text, *, formatted=False):
    """Plain catalog text is always escaped. Only the staged Impact list already has markup."""
    seen = set()

    def link(match):
        label = match[0]
        path = "/software/" + label.lower()
        if path in seen:
            return label
        seen.add(path)
        return f'<a class="tool-mention" href="{path}">{label}</a>'

    if not formatted:
        return TOOL.sub(link, escape(text))
    # Preserve existing emphasis. Never rewrite attributes or nest links.
    parts = re.split(r"(<a\b[^>]*>.*?</a>|<[^>]+>)", text, flags=re.S | re.I)
    return "".join(part if i % 2 else TOOL.sub(link, part) for i, part in enumerate(parts))
