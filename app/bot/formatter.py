import re

# Allow only Telegram-safe inline formatting tags
_ALLOWED_TAG_RE = re.compile(r"</?(?:b|i|code|pre|u|s)>", re.IGNORECASE)


def sanitize_telegram_html(text: str) -> str:
    """Escape stray < and > symbols while preserving valid Telegram HTML tags."""
    placeholders: list[str] = []

    def _stash(match: re.Match) -> str:
        placeholders.append(match.group(0).lower())
        return f"__TG_TAG_{len(placeholders) - 1}__"

    stashed = _ALLOWED_TAG_RE.sub(_stash, text)
    escaped = stashed.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    for idx, tag in enumerate(placeholders):
        escaped = escaped.replace(f"__TG_TAG_{idx}__", tag)
    return escaped


def chunk_message(text: str, limit: int = 4000) -> list[str]:
    """Split long formatted text at newline boundaries to stay under Telegram's 4096-char cap."""
    clean = sanitize_telegram_html(text).strip()
    if len(clean) <= limit:
        return [clean]

    chunks: list[str] = []
    current = ""
    for line in clean.splitlines(keepends=True):
        if len(line) > limit:
            if current:
                chunks.append(current.rstrip())
                current = ""
            for i in range(0, len(line), limit):
                chunks.append(line[i : i + limit])
        elif len(current) + len(line) > limit:
            chunks.append(current.rstrip())
            current = line
        else:
            current += line

    if current.strip():
        chunks.append(current.rstrip())
    return chunks
