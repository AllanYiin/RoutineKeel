"""Render RoutineKeel's Wiki sources for a local preview or the Wiki checkout."""

import argparse
import re
from pathlib import Path

PAGE_NAME = re.compile(r"[A-Za-z0-9_-]+\.md")
PAGE_LINK = re.compile(r"\]\(([A-Za-z0-9_-]+\.md)(#[^)]*)?\)")
MANIFEST_NAME = ".routinekeel-wiki-pages"


def render_pages(source: Path, wiki_url: str | None) -> dict[str, str]:
    files = {
        path.name: path
        for path in sorted(source.glob("*.md"))
        if path.is_file() and path.name != "README.md"
    }
    if "Home.md" not in files:
        raise ValueError("Wiki source must contain Home.md")
    for name in files:
        if not PAGE_NAME.fullmatch(name):
            raise ValueError(f"Invalid Wiki filename: {name}")

    prefix = f"{wiki_url.rstrip('/')}/" if wiki_url else ""

    def replace_link(match: re.Match[str]) -> str:
        target, fragment = match.groups()
        if target not in files:
            raise ValueError(f"Unknown Wiki page: {target}")
        return f"]({prefix}{target.removesuffix('.md')}{fragment or ''})"

    pages = {}
    for name, path in files.items():
        try:
            pages[name] = PAGE_LINK.sub(replace_link, path.read_text(encoding="utf-8"))
        except ValueError as error:
            raise ValueError(f"{name}: {error}") from error
    return pages


def write_pages(directory: Path, pages: dict[str, str]) -> None:
    for name, content in pages.items():
        (directory / name).write_text(content, encoding="utf-8", newline="\n")


def synchronize_checkout(checkout: Path, pages: dict[str, str]) -> None:
    if not (checkout / ".git").exists():
        raise ValueError("Wiki destination must be the root of a Git checkout")
    manifest = checkout / MANIFEST_NAME
    if manifest.is_symlink():
        raise ValueError(f"Invalid Wiki manifest: {manifest.name}")
    previous = set()
    if manifest.exists():
        previous = set(manifest.read_text(encoding="utf-8").splitlines())
    if any(name == "README.md" or not PAGE_NAME.fullmatch(name) for name in previous):
        raise ValueError(f"Invalid Wiki page name in {manifest.name}")

    stale = previous - pages.keys()
    for name in previous | pages.keys():
        path = checkout / name
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError(f"Wiki destination is not a regular page: {name}")

    for name in sorted(stale):
        (checkout / name).unlink(missing_ok=True)
    write_pages(checkout, pages)
    manifest.write_text("\n".join(sorted(pages)) + "\n", encoding="utf-8", newline="\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--wiki-url", help="use absolute links to this Wiki")
    destination = parser.add_mutually_exclusive_group(required=True)
    destination.add_argument(
        "--output", type=Path, help="write a preview to a new directory"
    )
    destination.add_argument("--wiki-checkout", type=Path, help="update a cloned Wiki")
    args = parser.parse_args()

    try:
        pages = render_pages(args.source, args.wiki_url)
        if args.output is not None:
            args.output.mkdir(parents=True, exist_ok=False)
            write_pages(args.output, pages)
        else:
            synchronize_checkout(args.wiki_checkout, pages)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")

    print(f"Rendered {len(pages)} Wiki pages.")


if __name__ == "__main__":
    main()
