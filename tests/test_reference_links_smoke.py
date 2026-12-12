"""参考链接地址校验的冒烟验证。"""

from __future__ import annotations

import unittest

from release_notes_studio.reference_links import normalize_reference_links


class ReferenceLinksSmokeTest(unittest.TestCase):
    def test_http_url_requires_a_hostname(self):
        with self.assertRaises(ValueError):
            normalize_reference_links([{"title": "无主机地址", "url": "http://:80"}])

    def test_http_url_rejects_whitespace_in_hostname(self):
        with self.assertRaises(ValueError):
            normalize_reference_links([{"title": "无效主机名", "url": "http://exa mple.com"}])

    def test_null_title_is_not_coerced_to_text(self):
        with self.assertRaises(ValueError):
            normalize_reference_links([{"title": None, "url": "https://example.com"}])

    def test_https_url_with_hostname_is_accepted(self):
        self.assertEqual(
            normalize_reference_links(
                [{"title": "文档", "url": "https://example.com/docs"}]
            ),
            [{"title": "文档", "url": "https://example.com/docs"}],
        )
