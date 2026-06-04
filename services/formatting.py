def md(value) -> str:
    """Escape user-controlled text for Telegram Markdown parse mode."""
    text = str(value)
    for char in ("\\", "_", "*", "`", "["):
        text = text.replace(char, f"\\{char}")
    return text
