import sys
import re
import subprocess
import urllib.request
import urllib.parse
import os
import tarfile
import time

from bs4 import BeautifulSoup

KOBO_SSH = "kobo"  # SSH host (from ~/.ssh/config or user@host)
KOBO_BOOKS_DIR = "/mnt/onboard/Books"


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
    print(f"Downloading {base_url}")
    soup = BeautifulSoup(fetch(base_url), "html.parser")

    for link in soup.find_all("link", rel="stylesheet"):
        href = link.get("href", "")
        if not href or href.startswith("data:"):
            continue
        css_url = urllib.parse.urljoin(base_url, href)
        css_filename = os.path.basename(urllib.parse.urlparse(css_url).path)
        css_dest = f"{paper_dir}/{css_filename}"
        try:
            data = fetch(css_url)
            with open(css_dest, "wb") as f:
                f.write(data)
            link["href"] = css_filename
        except Exception as e:
            print(f"  Warning: could not download {css_url}: {e}")

    for img in soup.find_all("img"):
        src = img.get("src", "")
        if not src or src.startswith("data:"):
            continue

        img_url = urllib.parse.urljoin(base_url, src)
        img_filename = os.path.basename(urllib.parse.urlparse(img_url).path)
        if not img_filename:
            continue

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
                    print(f"  Rate limited, waiting {wait}s...")
                    time.sleep(wait)
                else:
                    print(f"  Warning: could not download {img_url}: {e}")
                    break
            except Exception as e:
                print(f"  Warning: could not download {img_url}: {e}")
                break

    html_dest = f"{paper_dir}/index.html"
    with open(html_dest, "w", encoding="utf-8") as f:
        f.write(str(soup))
    print(f"Saved -> {html_dest}")


def send_to_kobo(paper_id: str) -> bool:
    """Use SCP to send the converted epub to the Kobo over SSH."""
    epub_path = f"papers/{paper_id}.epub"
    if not os.path.exists(epub_path):
        print(f"Error: {epub_path} not found.")
        return False

    dest = f"{KOBO_SSH}:{KOBO_BOOKS_DIR}/{paper_id}.epub"
    print(f"Sending {epub_path} -> {dest}")
    result = subprocess.run(["scp", epub_path, dest])
    if result.returncode != 0:
        print("Transfer failed.")
        return False

    print("Sent successfully.")
    return True


def main():
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <arxiv-url>")
        sys.exit(1)

    paper_id = extract_paper_id(sys.argv[1])
    print(f"Paper ID: {paper_id}")
#    download_source(paper_id)
    download_html(paper_id)


if __name__ == "__main__":
    main()
