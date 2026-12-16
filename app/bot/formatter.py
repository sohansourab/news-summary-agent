import html
import re

_ALLOWED_TAG_RE = re.compile(r"</?(?:b|i|code|pre|u|s)>", re.IGNORECASE)
_LI_OPEN_RE = re.compile(r"<li[^>]*>\s*", re.IGNORECASE)
_LI_CLOSE_RE = re.compile(r"\s*</li>", re.IGNORECASE)
_BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_UNSUPPORTED_BLOCK_RE = re.compile(r"</?(?:ul|ol|p|div|h[1-6])[^>]*>", re.IGNORECASE)


def sanitize_telegram_html(text: str) -> str:
    """Normalize unsupported HTML lists/entities and escape stray symbols for Telegram HTML."""
    normalized = html.unescape(text)
    normalized = _BR_RE.sub("\n", normalized)
    normalized = _LI_OPEN_RE.sub("• ", normalized)
    normalized = _LI_CLOSE_RE.sub("\n", normalized)
    normalized = _UNSUPPORTED_BLOCK_RE.sub("", normalized)

    placeholders: list[str] = []

    def _stash(match: re.Match) -> str:
        placeholders.append(match.group(0).lower())
        return f"__TG_TAG_{len(placeholders) - 1}__"

    stashed = _ALLOWED_TAG_RE.sub(_stash, normalized)
    escaped = stashed.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    for idx, tag in enumerate(placeholders):
        escaped = escaped.replace(f"__TG_TAG_{idx}__", tag)

    return re.sub(r"\n{3,}", "\n\n", escaped).strip()


def chunk_message(text: str, limit: int = 4000) -> list[str]:
    """Split long formatted text at newline boundaries to stay under Telegram's 4096-char cap."""
    clean = sanitize_telegram_html(text)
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
