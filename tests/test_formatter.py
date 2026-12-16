from app.bot.formatter import chunk_message, sanitize_telegram_html


def test_sanitize_preserves_valid_tags_and_escapes_math():
    raw = "<b>Result:</b> latency < 5ms & throughput > 100 tok/s using <code>TMA</code>"
    clean = sanitize_telegram_html(raw)
    assert "<b>Result:</b>" in clean
    assert "<code>TMA</code>" in clean
    assert "&lt; 5ms &amp; throughput &gt;" in clean


def test_chunk_message_splits_cleanly_at_newlines():
    text = "Line 1\nLine 2\nLine 3\nLine 4"
    chunks = chunk_message(text, limit=14)
    assert chunks == ["Line 1\nLine 2", "Line 3\nLine 4"]


def test_sanitize_converts_html_lists_and_unescapes_entities():
    raw = "<ul><li>Telangana seeks &lt;code&gt;&#8377;30,000 crore&lt;/code&gt;</li></ul>"
    clean = sanitize_telegram_html(raw)
    assert clean == "• Telangana seeks <code>₹30,000 crore</code>"
