from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch

from verify_sitemap import ROOT, SITEMAP, ROBOTS, locations, verify


def xml(*urls):
    entries = "".join(f"<url><loc>{url}</loc></url>" for url in urls)
    return f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{entries}</urlset>'.encode()


@patch("verify_sitemap.time.sleep")
class Verification(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dist = Path(folder.name)
        self.before = self.dist / "before.xml"
        self.old = ROOT + "/about/"
        self.new = ROOT + "/wines/new/"
        self.sitemap = xml(self.old, self.new)
        self.robots = f"User-agent: *\nAllow: /\nSitemap: {SITEMAP}\n".encode()
        (self.dist / "sitemap.xml").write_bytes(self.sitemap)
        (self.dist / "robots.txt").write_bytes(self.robots)
        self.before.write_bytes(xml(self.old))

    def remote(self, url, page=False):
        return None if page else {SITEMAP: self.sitemap, ROBOTS: self.robots}[url]

    def test_verifies_only_added_urls(self, _):
        with patch("verify_sitemap.fetch", side_effect=self.remote) as fetch:
            verify(self.dist, self.before)
        fetch.assert_any_call(self.new, page=True)
        self.assertEqual(fetch.call_count, 3)

    def test_no_snapshot_checks_every_url(self, _):
        self.before.unlink()
        with patch("verify_sitemap.fetch", side_effect=self.remote) as fetch:
            verify(self.dist, self.before)
        for url in (self.old, self.new):
            fetch.assert_any_call(url, page=True)

    def test_rejects_mismatched_files(self, _):
        for target in (SITEMAP, ROBOTS):
            def remote(url):
                return b"wrong" if url == target else self.remote(url)
            with self.subTest(url=target), patch("verify_sitemap.fetch", side_effect=remote):
                with self.assertRaisesRegex(ValueError, "differs"):
                    verify(self.dist, self.before)

    def test_fails_for_broken_new_page(self, _):
        def remote(url, page=False):
            if page:
                raise ValueError("HTTP 404")
            return self.remote(url)

        with patch("verify_sitemap.fetch", side_effect=remote):
            with self.assertRaisesRegex(ValueError, "1 of 1"):
                verify(self.dist, self.before)

    def test_rejects_offsite_duplicate_and_empty(self, _):
        for body in (xml("https://preview.test/news/"), xml(self.old, self.old), xml()):
            with self.assertRaises(ValueError):
                locations(body)


if __name__ == "__main__":
    main()
