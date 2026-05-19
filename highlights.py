#!/usr/bin/env python3
"""View highlights and notes from Kobo all-books.json exports."""

import json
import sys
from datetime import datetime
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt
from rich.table import Table
from rich.text import Text
from rich import box

console = Console()

COLOR_MAP = {
    "yellow": "yellow",
    "red": "red",
    "blue": "blue",
    "green": "green",
    "pink": "magenta",
    "purple": "purple",
}


def load_books(path: Path) -> list[dict]:
    with open(path) as f:
        data = json.load(f)
    return data.get("documents", [])


def format_timestamp(ts: int) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


def display_book_list(books: list[dict]) -> None:
    table = Table(box=box.SIMPLE_HEAVY, show_header=True, header_style="bold cyan")
    table.add_column("#", style="dim", width=4)
    table.add_column("Title")
    table.add_column("Author", style="italic")
    table.add_column("Highlights", justify="right", style="yellow")

    for i, book in enumerate(books, 1):
        title = book.get("title") or book.get("file", "Unknown")
        author = book.get("author", "Unknown Author")
        count = len(book.get("entries", []))
        table.add_row(str(i), title, author, str(count))

    console.print(table)


def display_highlights(book: dict) -> None:
    title = book.get("title") or book.get("file", "Unknown")
    author = book.get("author", "Unknown Author")
    entries = book.get("entries", [])

    console.print()
    console.print(Panel(
        f"[bold]{title}[/bold]\n[italic dim]{author}[/italic dim]",
        style="cyan",
        expand=False,
    ))
    console.print()

    if not entries:
        console.print("[dim]No highlights found.[/dim]")
        return

    current_chapter = None

    for entry in entries:
        chapter = entry.get("chapter", "")
        if chapter != current_chapter:
            current_chapter = chapter
            if chapter:
                console.rule(f"[bold dim]{chapter}[/bold dim]")
                console.print()

        sort = entry.get("sort", "highlight")
        color = COLOR_MAP.get(entry.get("color", "yellow"), "yellow")
        text = entry.get("text", "").replace("\n", " ").strip()
        note = entry.get("note", "").strip() if entry.get("note") else None
        page = entry.get("page")
        ts = entry.get("time")

        meta_parts = []
        if page:
            meta_parts.append(f"p.{page}")
        if ts:
            meta_parts.append(format_timestamp(ts))
        if sort == "note" and not text:
            line = Text()
            line.append("Note: ", style="bold green")
            line.append(note or "")
            console.print(line)
        else:
            line = Text()
            line.append(text, style=f"italic {color}")
            if note:
                line.append("  —  ", style="dim")
                line.append(note, style="green")
            if meta_parts:
                line.append("  —  ", style="dim")
                line.append(f" {' · '.join(meta_parts)}", style="bold")
            console.print(line)
        console.print()


def prompt_book(books: list[dict], show_list: bool = True) -> dict | None:
    if show_list:
        display_book_list(books)
    console.print()
    choice = Prompt.ask(
        "[cyan]Book number[/cyan], [bold]l[/bold] list, [bold]q[/bold] quit",
        default="q",
    )
    if choice.lower() == "q":
        return None
    if choice.lower() == "l":
        display_book_list(books)
        return prompt_book(books, show_list=False)
    try:
        idx = int(choice) - 1
        if 0 <= idx < len(books):
            return books[idx]
        console.print("[red]Invalid selection.[/red]")
    except ValueError:
        console.print("[red]Please enter a number.[/red]")
    return prompt_book(books, show_list=False)


def main() -> None:
    if len(sys.argv) < 2:
        candidates = sorted(Path(".").glob("*.json"))
        if not candidates:
            console.print("[red]Usage: highlights.py <all-books.json>[/red]")
            sys.exit(1)
        path = candidates[-1]
        console.print(f"[dim]Using {path}[/dim]")
    else:
        path = Path(sys.argv[1])

    if not path.exists():
        console.print(f"[red]File not found: {path}[/red]")
        sys.exit(1)

    books = load_books(path)
    if not books:
        console.print("[red]No documents found in file.[/red]")
        sys.exit(1)

    console.print("[bold cyan]Kobo Highlights Viewer[/bold cyan]\n")
    show_list = True
    while True:
        book = prompt_book(books, show_list=show_list)
        show_list = False
        if book is None:
            break
        display_highlights(book)


if __name__ == "__main__":
    main()