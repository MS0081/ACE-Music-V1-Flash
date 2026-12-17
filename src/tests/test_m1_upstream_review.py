"""Read-only official review reports changes and rejects a rewritten history."""
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from tools import review_m1_upstream as upstream


class UpstreamReviewTest(unittest.TestCase):
    def test_reports_pending_and_changed_files(self):
        base, latest = 'a' * 40, 'b' * 40
        with (patch.object(upstream, 'git', side_effect=[latest, latest + ' fix', 'M\tsrc/web/app.js']),
              patch.object(upstream.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as check):
            result = upstream.review(base)
        self.assertTrue(result['pending'])
        self.assertEqual(result['files'], ['M\tsrc/web/app.js'])
        check.assert_called_once_with(['git', 'merge-base', '--is-ancestor', base, latest], cwd=upstream.ROOT)

    def test_matches_current_official_and_rejects_rewritten_history(self):
        base = 'a' * 40
        with (patch.object(upstream, 'git', side_effect=[base, '', '']),
              patch.object(upstream.subprocess, 'run', return_value=SimpleNamespace(returncode=0))):
            self.assertFalse(upstream.review(base)['pending'])
        with (patch.object(upstream, 'git', return_value='b' * 40),
              patch.object(upstream.subprocess, 'run', return_value=SimpleNamespace(returncode=1))):
            with self.assertRaisesRegex(ValueError, 'not an ancestor'):
                upstream.review(base)
        with self.assertRaisesRegex(ValueError, 'full Git commit SHA'):
            upstream.review('HEAD')
