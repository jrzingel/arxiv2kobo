import sys
import re
import subprocess
import urllib.request
import urllib.parse
import os
import tarfile
import time
import shutil

from bs4 import BeautifulSoup
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, BarColumn, TaskProgressColumn, TextColumn, TimeElapsedColumn
from rich.prompt import Prompt

console = Console()

KOBO_SSH = "kobo"  # SSH host (from ~/.ssh/config or user@host)
KOBO_BOOKS_DIR = "/mnt/onboard/papers"
KOBO_USB_MOUNT = "/Volumes/KOBOeReader"  # macOS USB mount point


def extract_paper_id(url: str) -> str:
    match = re.search(r"arxiv\.org/(?:abs|src|pdf)/([^\s/?#]+)", url)
    if not match:
        raise ValueError(f"Could not extract paper ID from URL: {url}")
    return match.group(1)


def download_source(paper_id: str) -> None:
    os.makedirs("output", exist_ok=True)
    url = f"https://arxiv.org/src/{paper_id}"
    filename = f"output/{paper_id}.tar.gz"
    print(f"Downloading {url} -> {filename}")
    #    urllib.request.urlretrieve(url, filename)  # for testing skip this

    extract_dir = f"output/{paper_id}"
    os.makedirs(extract_dir, exist_ok=True)
    print(f"Extracting -> {extract_dir}/")
    with tarfile.open(filename) as tar:
        tar.extractall(extract_dir)
    print("Done.")


HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
}


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={**HEADERS, "Referer": "https://ar5iv.org/"})
    with urllib.request.urlopen(req) as response:
        return response.read()


def download_html(paper_id: str) -> None:
    """Download the rendered HTML from ar5iv.org, with images saved locally."""
    paper_dir = f"papers/{paper_id}"
    os.makedirs(paper_dir, exist_ok=True)

    base_url = f"https://ar5iv.org/html/{paper_id}"

    with Progress(SpinnerColumn(), TextColumn("{task.description}"), TimeElapsedColumn(), console=console) as spinner:
        task = spinner.add_task(f"Fetching [bold]{base_url}[/bold]")
        soup = BeautifulSoup(fetch(base_url), "html.parser")
        spinner.update(task, description="Stripping scripts")
        for script in soup.find_all("script"):
            script.decompose()

        spinner.update(task, description="Downloading stylesheets")
        for link in soup.find_all("link", rel="stylesheet"):
            href = link.get("href", "")
            if not href or href.startswith("data:"):
                continue
            css_url = urllib.parse.urljoin(base_url, href)
            css_filename = os.path.basename(urllib.parse.urlparse(css_url).path)
            css_dest = f"{paper_dir}/{css_filename}"
            try:
                css_data = fetch(css_url)
                font_refs = re.findall(r'url\(["\']?([^)"\']+)["\']?\)', css_data.decode("utf-8", errors="ignore"))
                for font_ref in font_refs:
                    if font_ref.startswith("data:"):
                        continue
                    font_url = urllib.parse.urljoin(css_url, font_ref)
                    font_filename = os.path.basename(urllib.parse.urlparse(font_url).path)
                    spinner.update(task, description=f"Downloading font [dim]{font_filename}[/dim]")
                    try:
                        with open(f"{paper_dir}/{font_filename}", "wb") as f:
                            f.write(fetch(font_url))
                        css_data = css_data.replace(font_ref.encode(), font_filename.encode())
                    except Exception as e:
                        console.print(f"  [yellow]Warning:[/yellow] could not download font {font_url}: {e}")
                with open(css_dest, "wb") as f:
                    f.write(css_data)
                link["href"] = css_filename
            except Exception as e:
                console.print(f"  [yellow]Warning:[/yellow] could not download {css_url}: {e}")

    imgs = [img for img in soup.find_all("img") if img.get("src") and not img["src"].startswith("data:")]

    with Progress(
        SpinnerColumn(),
        TextColumn("{task.description}"),
        BarColumn(),
        TaskProgressColumn(),
        TimeElapsedColumn(),
        console=console,
    ) as progress:
        task = progress.add_task("Downloading images", total=len(imgs))
        for img in imgs:
            src = img["src"]
            img_url = urllib.parse.urljoin(base_url, src)
            img_filename = os.path.basename(urllib.parse.urlparse(img_url).path)
            if not img_filename:
                progress.advance(task)
                continue

            progress.update(task, description=f"Downloading [dim]{img_filename}[/dim]")
            img_dest = f"{paper_dir}/{img_filename}"
            for attempt in range(5):
                try:
                    data = fetch(img_url)
                    with open(img_dest, "wb") as f:
                        f.write(data)
                    img["src"] = img_filename
                    break
                except urllib.error.HTTPError as e:
                    if e.code == 429:
                        wait = 5 * (attempt + 1)
                        progress.update(task, description=f"[yellow]Rate limited[/yellow], retrying in {wait}s")
                        time.sleep(wait)
                    else:
                        console.print(f"  [yellow]Warning:[/yellow] could not download {img_url}: {e}")
                        break
                except Exception as e:
                    console.print(f"  [yellow]Warning:[/yellow] could not download {img_url}: {e}")
                    break
            progress.advance(task)

    html_dest = f"{paper_dir}/index.html"
    with open(html_dest, "w", encoding="utf-8") as f:
        f.write(str(soup))
    console.print(f"[green]Saved[/green] {html_dest}")


def prepare_for_kobo(paper_id: str):
    """Stage a Kobo-friendly layout in kobo/ then SCP it to the device."""
    paper_dir = f"papers/{paper_id}"
    if not os.path.exists(paper_dir):
        console.print(f"[red]Error:[/red] {paper_dir} not found.")
        return False

    # --- Stage files ---
    kobo_assets_dir = f"kobo/assets/{paper_id}"
    os.makedirs(kobo_assets_dir, exist_ok=True)

    with Progress(SpinnerColumn(), TextColumn("{task.description}"), TimeElapsedColumn(), console=console) as spinner:
        task = spinner.add_task("Preparing Kobo layout...")

        # Read and rewrite the HTML so asset paths point to assets/<paper_id>/
        with open(f"{paper_dir}/index.html", encoding="utf-8") as f:
            soup = BeautifulSoup(f, "html.parser")

        title_tag = soup.find("title")
        title = title_tag.get_text(strip=True) if title_tag else paper_id
        # Sanitise for use as a filename
        safe_title = re.sub(r'[<>:"/\\|?*]', "", title).strip() or paper_id

        for link in soup.find_all("link", rel="stylesheet"):
            href = link.get("href", "")
            if href and not href.startswith("data:"):
                link["href"] = f"assets/{paper_id}/{os.path.basename(href)}"

        for img in soup.find_all("img"):
            src = img.get("src", "")
            if src and not src.startswith("data:"):
                img["src"] = f"assets/{paper_id}/{os.path.basename(src)}"

        kobo_html = f"kobo/{safe_title}.html"
        with open(kobo_html, "w", encoding="utf-8") as f:
            f.write(str(soup))

        # Copy all assets (images, CSS, fonts) into kobo/assets/<paper_id>/
        for filename in os.listdir(paper_dir):
            if filename == "index.html":
                continue
            shutil.copy2(f"{paper_dir}/{filename}", f"{kobo_assets_dir}/{filename}")

    console.print(f"  Title:  [bold]{safe_title}[/bold]")
    console.print(f"  HTML:   [dim]kobo/{safe_title}.html[/dim]")
    console.print(f"  Assets: [dim]{kobo_assets_dir}/[/dim]")
    return safe_title


def send_via_scp(paper_id: str) -> bool:
    safe_title = prepare_for_kobo(paper_id)
    if not safe_title:
        return False

    kobo_html = f"kobo/{safe_title}.html"
    kobo_assets_dir = f"kobo/assets/{paper_id}"

    with Progress(SpinnerColumn(), TextColumn("{task.description}"), TimeElapsedColumn(), console=console) as spinner:
        task = spinner.add_task(f"Sending [bold]{safe_title}.html[/bold]...")
        r1 = subprocess.run(
            ["scp", kobo_html, f"{KOBO_SSH}:{KOBO_BOOKS_DIR}/{safe_title}.html"],
            capture_output=True,
        )
        spinner.update(task, description="Sending assets...")
        r2 = subprocess.run(
            ["scp", "-r", kobo_assets_dir, f"{KOBO_SSH}:{KOBO_BOOKS_DIR}/assets/{paper_id}"],
            capture_output=True,
        )

    for r in (r1, r2):
        if r.returncode != 0:
            console.print(f"[red]Transfer failed:[/red] {r.stderr.decode().strip()}")
            return False

    console.print(f"[green]Sent successfully.[/green] Open [dim]{KOBO_BOOKS_DIR}/{safe_title}.html[/dim] in KOReader.")
    return True


def send_via_usb(paper_id: str) -> bool:
    books_dir = f"{KOBO_USB_MOUNT}/papers"
    if not os.path.exists(KOBO_USB_MOUNT):
        console.print(f"[red]Error:[/red] Kobo not found at {KOBO_USB_MOUNT}. Is it connected via USB?")
        return False

    safe_title = prepare_for_kobo(paper_id)
    if not safe_title:
        return False

    kobo_html = f"kobo/{safe_title}.html"
    kobo_assets_dir = f"kobo/assets/{paper_id}"

    with Progress(SpinnerColumn(), TextColumn("{task.description}"), TimeElapsedColumn(), console=console) as spinner:
        task = spinner.add_task(f"Copying [bold]{safe_title}.html[/bold]...")
        shutil.copy2(kobo_html, f"{books_dir}/{safe_title}.html")
        spinner.update(task, description="Copying assets...")
        shutil.copytree(kobo_assets_dir, f"{books_dir}/assets/{paper_id}", dirs_exist_ok=True)

    console.print(f"[green]Copied successfully.[/green] Open [dim]papers/{safe_title}.html[/dim] in KOReader.")
    return True


def main():
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <arxiv-url>")
        sys.exit(1)

    paper_id = extract_paper_id(sys.argv[1])
    console.print(f"Paper ID: [bold cyan]{paper_id}[/bold cyan]")
#    download_source(paper_id)
    download_html(paper_id)

    choice = Prompt.ask(
        "\nSend to Kobo?",
        choices=["scp", "usb", "n"],
        default="n",
    )
    if choice == "scp":
        send_via_scp(paper_id)
    elif choice == "usb":
        send_via_usb(paper_id)


if __name__ == "__main__":
    main()
