# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Emit a comment-stripped Python excerpt without editing or executing source."""

import argparse
import hashlib
import io
import re
import tokenize
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--start", type=int, required=True)
    parser.add_argument("--end", type=int, required=True)
    args = parser.parse_args()
    raw = args.path.read_bytes()
    encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
    source = raw.decode(encoding)
    # Use the tokenizer's line boundaries, including when a string contains a form feed.
    lines = io.StringIO(source).readlines()
    if not 1 <= args.start <= args.end <= len(lines):
        parser.error("excerpt range is outside source")
    # Tokenize the whole file, so indentation/context and multiline strings survive.
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except (tokenize.TokenError, IndentationError, SyntaxError) as exc:
        parser.error(str(exc))
    directive = re.compile(
        r"^#\s*(?:!|.*coding[:=]|type:|noqa\b|fmt:|isort:|pyright:|mypy:|pragma:|ruff:|pylint:|nosec\b|\[(?:/?if|/?else))"
    )
    for token in tokens:
        if token.type == tokenize.COMMENT and not directive.match(token.string):
            row, column = token.start
            text = lines[row - 1]
            lines[row - 1] = text[:column] + " " * len(token.string) + text[token.end[1] :]
    excerpt = "".join(lines[args.start - 1 : args.end])
    # Hash on stderr keeps provenance out of the fresh reader prompt.
    import sys

    print("source_sha256=" + hashlib.sha256(raw).hexdigest(), file=sys.stderr)
    print("Describe behavior, assumptions, side effects, failure cases and uncertainties.\n")
    print(excerpt, end="")


if __name__ == "__main__":
    main()
