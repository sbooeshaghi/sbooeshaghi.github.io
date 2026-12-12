"""Release, verification and discovery checks that never contact an external service."""
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

from flask import Flask, request

from backend import discovery_admin, indexnow
from backend.bylines import authors
from backend.research_links import link_tools


class DiscoveryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)

    def test_owners_must_supply_public_tokens_and_cannot_inject_markup(self):
        self.assertEqual(discovery_admin.verification_tags(self.state), "")
        (self.state / "google").write_text('test"><script>')
        (self.state / "bing").write_text("abcdef0123456789")
        tags = discovery_admin.verification_tags(self.state)
        self.assertEqual(tags, '<meta name="msvalidate.01" content="abcdef0123456789">')
        (self.state / "google").write_text("sample1234567_T-j")
        self.assertIn('name="google-site-verification"', discovery_admin.verification_tags(self.state))

    def test_aggregate_omits_user_details_and_unrecognized_paths(self):
        app = Flask(__name__)
        app.add_url_rule("/software/<slug>", "object_page", lambda slug: "")
        for agent in ("Firefox", "OAI-SearchBot/1.0", "OAI-SearchBot/1.1"):
            with app.test_request_context("/software/ffq?private-query",
                                          headers={"User-Agent": agent, "Referer": "private-referrer"}):
                discovery_admin.count_request(self.state, request, 200)
        with app.test_request_context("/private-missing", headers={"User-Agent": "Googlebot/2.1"}):
            discovery_admin.count_request(self.state, request, 404)
        with closing(sqlite3.connect(self.state / "crawls.sqlite")) as db:
            self.assertEqual(set(db.execute("SELECT bot,path,status,hits FROM visits")), {
                ("OAI-SearchBot", "/software/ffq", 200, 2), ("Googlebot", "(error)", 404, 1)})
        self.assertNotIn(b"private", (self.state / "crawls.sqlite").read_bytes())

    def test_tool_links_preserve_text_and_skip_existing_links(self):
        self.assertEqual(link_tools("<ffq> & ffq"),
                         '&lt;<a class="tool-mention" href="/software/ffq">ffq</a>&gt; &amp; ffq')
        html = '<a href="/ffq">ffq</a> <strong>kITE</strong> and kb-python'
        linked = link_tools(html, formatted=True)
        self.assertIn('<a href="/ffq">ffq</a>', linked)
        self.assertIn('href="/software/kite"', linked)
        self.assertIn('href="/software/kb-python"', linked)
        self.assertEqual(linked.count("<a "), 3)

    def test_consortium_headers_are_not_authors(self):
        names = ["IGVF Consortium", "Project Design", "U01HG011952", "Example Author"]
        self.assertEqual([a["name"] for a in authors([{"name": n} for n in names])],
                         ["IGVF Consortium", "Example Author"])
        self.assertEqual(list(authors([{"name": "Mapping"}])), [{"name": "Mapping"}])

    @patch.object(indexnow, "urlopen")
    @patch.object(indexnow, "read")
    @patch.object(indexnow, "snapshot")
    def test_indexnow_requires_public_key_and_retries_exact_changes(self, snapshot, read, send):
        base = indexnow.ORIGIN
        before = {base + "/": "same", base + "/old": "old", base + "/work/a": "a"}
        snapshot.return_value = {base + "/": "same", base + "/new": "new", base + "/work/a": "b"}
        indexnow.notify(self.state)
        snapshot.assert_not_called()
        read.return_value = b"wrong"
        with patch.object(indexnow.sys, "stdin", io.StringIO(json.dumps(before))), self.assertRaises(ValueError):
            indexnow.notify(self.state, enable=True)
        send.assert_not_called()
        key = (self.state / "indexnow").read_bytes()
        read.side_effect = lambda url: b'{"status":"ok"}' if url.endswith("healthz") else key
        send.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            indexnow.notify(self.state)
        self.assertEqual(json.loads((self.state / "notified.json").read_text()), before)
        send.side_effect = None
        resp = send.return_value.__enter__.return_value
        resp.status, resp.geturl.return_value = 202, indexnow.ENDPOINT
        indexnow.notify(self.state)
        payload = json.loads(send.call_args.args[0].data)
        self.assertEqual(payload["urlList"], [base + "/new", base + "/old", base + "/work/a"])
        indexnow.notify(self.state)
        self.assertEqual(send.call_count, 2)
