"""Check the public FineVines sitemap after deployment. No Google credentials."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree
import argparse
import sys
import time

ROOT = "https://finevines.com"
SITEMAP = ROOT + "/sitemap.xml"
ROBOTS = ROOT + "/robots.txt"
NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
LIMIT = 10 * 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch(url, page=False):
    request = Request(url, headers={"User-Agent": "FineVines-PostDeploy/1.0",
                                    "Cache-Control": "no-cache"})
    with build_opener(NoRedirect()).open(request, timeout=8) as response:
        if response.status != 200:
            raise ValueError(f"HTTP {response.status}: {url}")
        if page:
            if response.headers.get_content_type() != "text/html":
                raise ValueError(f"not HTML: {url}")
            return
        data = response.read(LIMIT + 1)
        if len(data) > LIMIT:
            raise ValueError(f"response exceeds {LIMIT} bytes: {url}")
        return data


def locations(data):
    root = ElementTree.fromstring(data)
    if root.tag != NS + "urlset":
        raise ValueError("expected a sitemap URL set")
    urls = set()
    for item in root.findall(NS + "url"):
        value = item.findtext(NS + "loc", "")
        if not value or any(ord(c) <= 32 or ord(c) == 127 for c in value):
            raise ValueError(f"invalid sitemap URL: {value!r}")
        parsed = urlsplit(value)
        if (parsed.scheme != "https" or parsed.netloc != "finevines.com" or
                not parsed.path or parsed.query or parsed.fragment or value in urls):
            raise ValueError(f"noncanonical or duplicate sitemap URL: {value!r}")
        urls.add(value)
    if not urls:
        raise ValueError("empty sitemap")
    return urls


def snapshot(path):
    try:
        data = fetch(SITEMAP)
        count = len(locations(data))
    except (ValueError, ElementTree.ParseError, OSError) as exc:
        print(f"::warning::No prior sitemap snapshot ({exc}); all live URLs will be checked.")
        return
    path.write_bytes(data)
    print(f"Captured {count} pre-deploy URLs.")


def retry(operation):
    for delay in (0, 2, 5, 10):
        time.sleep(delay)
        try:
            return operation()
        except (ValueError, OSError) as exc:
            error = exc
    raise error


def verify(dist, snapshot_path):
    expected = (dist / "sitemap.xml").read_bytes()
    robots = (dist / "robots.txt").read_bytes()
    urls = locations(expected)
    directives = [line.strip().split(":", 1)[1].strip()
                  for line in robots.decode().splitlines()
                  if line.strip().lower().startswith("sitemap:")]
    if directives != [SITEMAP]:
        raise ValueError(f"production robots.txt must advertise only {SITEMAP}")

    def verify_files():
        if fetch(SITEMAP) != expected:
            raise ValueError("public sitemap.xml differs from the published build")
        if fetch(ROBOTS) != robots:
            raise ValueError("public robots.txt differs from the published build")

    retry(verify_files)
    previous = locations(snapshot_path.read_bytes()) if snapshot_path.exists() else set()
    added = sorted(urls - previous)

    def probe(url):
        try:
            retry(lambda: fetch(url, page=True))
        except (HTTPError, URLError, ValueError, OSError) as exc:
            return f"{url}: {exc}"
        return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        errors = [error for error in pool.map(probe, added) if error]
    for error in errors[:20]:
        print(error, file=sys.stderr)
    if errors:
        raise ValueError(f"{len(errors)} of {len(added)} sitemap page checks failed")
    print(f"Public robots.txt and sitemap match the build ({len(urls)} URLs); "
          f"{len(added)} new URLs returned HTML with HTTP 200.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("snapshot", "verify"))
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--dist", type=Path, default=Path("dist"))
    args = parser.parse_args()
    if args.mode == "snapshot":
        snapshot(args.snapshot)
    else:
        try:
            verify(args.dist, args.snapshot)
        except (ValueError, ElementTree.ParseError, OSError) as exc:
            parser.exit(1, f"Sitemap verification failed: {exc}\n")


if __name__ == "__main__":
    main()
