import sqlite3
import datetime
from pathlib import Path


def connect(db_path: str) -> sqlite3.Connection:
    path = Path(db_path)
    if not path.exists():
        raise FileNotFoundError(f"Database not found: {db_path}")
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def list_books(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    cursor = conn.execute(
        """
        SELECT id, title, authors, pages, total_read_time, total_read_pages,
               last_open
        FROM book
        ORDER BY last_open DESC
        """
    )
    return cursor.fetchall()


def get_reading_sessions(conn: sqlite3.Connection, book_id: int) -> list[sqlite3.Row]:
    """Return per-page reading sessions for a book, ordered by start time."""
    cursor = conn.execute(
        """
        SELECT page, start_time, duration, total_pages
        FROM page_stat_data
        WHERE id_book = ?
        ORDER BY start_time
        """,
        (book_id,),
    )
    return cursor.fetchall()


def get_book_by_title(conn: sqlite3.Connection, title_fragment: str) -> sqlite3.Row | None:
    cursor = conn.execute(
        "SELECT * FROM book WHERE title LIKE ? ORDER BY last_open DESC LIMIT 1",
        (f"%{title_fragment}%",),
    )
    return cursor.fetchone()


def format_duration(seconds: int) -> str:
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}h {m}m {s}s"
    if m:
        return f"{m}m {s}s"
    return f"{s}s"


def print_books(books: list[sqlite3.Row]) -> None:
    print(f"{'ID':>4}  {'Title':<50}  {'Authors':<30}  {'Pages':>6}  {'Read time':>10}")
    print("-" * 110)
    for b in books:
        last_open = (
            datetime.datetime.fromtimestamp(b["last_open"]).strftime("%Y-%m-%d")
            if b["last_open"]
            else "never"
        )
        print(
            f"{b['id']:>4}  {(b['title'] or '')[:50]:<50}  "
            f"{(b['authors'] or '')[:30]:<30}  "
            f"{(b['pages'] or 0):>6}  "
            f"{format_duration(b['total_read_time'] or 0):>10}  "
            f"(last: {last_open})"
        )


def print_reading_sessions(
    conn: sqlite3.Connection, book_id: int, title: str
) -> None:
    sessions = get_reading_sessions(conn, book_id)
    if not sessions:
        print(f"No reading sessions found for book id={book_id}.")
        return

    total = sum(s["duration"] for s in sessions)
    print(f"\nReading sessions for: {title}")
    print(f"{'Page':>6}  {'Date':<20}  {'Duration':>10}")
    print("-" * 45)
    for s in sessions:
        date = datetime.datetime.fromtimestamp(s["start_time"]).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        print(f"{s['page']:>6}  {date:<20}  {format_duration(s['duration']):>10}")
    print("-" * 45)
    print(f"{'Total':>6}  {'':20}  {format_duration(total):>10}")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Extract reading stats from a KOReader statistics database.")
    parser.add_argument("db", help="Path to statistics.sqlite3")
    parser.add_argument("--book", help="Title fragment to filter a specific book's sessions")
    parser.add_argument("--id", type=int, dest="book_id", help="Book ID to show sessions for")
    args = parser.parse_args()

    conn = connect(args.db)

    if args.book_id:
        cursor = conn.execute("SELECT * FROM book WHERE id = ?", (args.book_id,))
        book = cursor.fetchone()
        if book is None:
            print(f"No book with id={args.book_id}.")
        else:
            print_reading_sessions(conn, book["id"], book["title"])
    elif args.book:
        book = get_book_by_title(conn, args.book)
        if book is None:
            print(f"No book matching '{args.book}'.")
        else:
            print_reading_sessions(conn, book["id"], book["title"])
    else:
        books = list_books(conn)
        print(f"\n{len(books)} book(s) in database:\n")
        print_books(books)

    conn.close()