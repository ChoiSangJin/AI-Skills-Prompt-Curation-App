import importlib.util
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    'public_cache', Path(__file__).parents[1] / 'tool' / 'update-public-cache.py')
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class PublicCacheTest(unittest.TestCase):
    def test_merge_reserves_a_share_for_each_topic(self):
        per_topic = [
            [{'full_name': f'large/{i}', 'stargazers_count': 1000 - i}
             for i in range(20)],
            [{'full_name': f'small/{i}', 'stargazers_count': 20 - i}
             for i in range(20)],
        ]
        merged = MODULE.merge_topics(per_topic)
        self.assertEqual(len(merged), MODULE.PAGE_SIZE)
        self.assertGreaterEqual(
            len([item for item in merged if item['full_name'].startswith('small/')]),
            MODULE.PAGE_SIZE // 2)

    def test_merge_deduplicates_repositories(self):
        shared = {'full_name': 'same/repo', 'stargazers_count': 50}
        merged = MODULE.merge_topics([[shared], [shared]])
        self.assertEqual([item['full_name'] for item in merged], ['same/repo'])


    def test_daily_issue_uses_measured_growth_and_excludes_recent_picks(self):
        now = datetime(2026, 11, 20, 20, tzinfo=timezone.utc)
        today = '2026-11-21'
        growth = {'full_name': 'a/growth', 'stargazers_count': 15}
        updated = {'full_name': 'a/updated', 'stargazers_count': 40,
                   'pushed_at': '2026-11-20T00:00:00Z'}
        new = {'full_name': 'a/new', 'stargazers_count': 20}
        repeated = {'full_name': 'a/repeated', 'stargazers_count': 90,
                    'pushed_at': '2026-11-20T00:00:00Z'}
        feeds = {'popular': {'Skills': [growth, updated, new, repeated]}}
        previous = {
            'generated_at': (now - timedelta(hours=6)).isoformat(),
            'feeds': {'popular': {'Skills': [
                {**growth, 'stargazers_count': 10}, updated, repeated]}},
            'daily': {'2026-11-20': [{'repo': repeated}]},
        }

        result = MODULE.daily_curation(feeds, previous, now)
        picks = result['daily'][today]
        self.assertEqual([(p['kind'], p['repo']['full_name'], p['evidence']) for p in picks],
                         [('new', 'a/new', today), ('growth', 'a/growth', 5),
                          ('updated', 'a/updated', updated['pushed_at'])])

        rerun = MODULE.daily_curation(
            {'popular': {'Skills': [{**growth, 'stargazers_count': 100}]}},
            {**previous, **result, 'feeds': feeds}, now + timedelta(hours=2))
        self.assertEqual(rerun['daily'][today], picks)

    def test_first_snapshot_does_not_invent_star_growth(self):
        now = datetime(2026, 11, 21, tzinfo=timezone.utc)
        feeds = {'popular': {'Skills': [{'full_name': 'a/only', 'stargazers_count': 20}]}}
        picks = MODULE.daily_curation(feeds, {}, now)['daily']['2026-11-21']
        self.assertEqual([p['kind'] for p in picks], ['new'])


if __name__ == '__main__':
    unittest.main()
