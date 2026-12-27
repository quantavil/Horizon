"""Markdown patterns shared by the digest writers."""

import re

MARKDOWN_BACKSLASH_RE = re.compile(r"\\([\\`*_{}\[\]()<>#!|+.-])")
