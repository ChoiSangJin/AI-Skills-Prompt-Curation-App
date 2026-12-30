#!/usr/bin/env python3
import argparse
import json
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

CATEGORIES = {
    'Skills': (['agent-skills', 'claude-skills', 'claude-code-skills'], 30, 3),
    'MCP / Agent': (['mcp-server', 'model-context-protocol'], 50, 10),
    'Coding Rules': (['cursor-rules', 'claude-code', 'coding-agent'], 30, 5),
    'Prompts': (['prompt-engineering', 'awesome-prompts', 'midjourney-prompts'], 100, 10),
}
PAGE_SIZE = 20
KST = timezone(timedelta(hours=9))


def merge_topics(per_topic):
    picked = {}
    quota = PAGE_SIZE // len(per_topic)
    for items in per_topic:
        for item in sorted(items, key=lambda value: value['stargazers_count'], reverse=True)[:quota]:
            picked.setdefault(item['full_name'], item)
    remaining = sorted(
        (item for items in per_topic for item in items),
        key=lambda value: value['stargazers_count'], reverse=True)
    for item in remaining:
        if len(picked) >= PAGE_SIZE:
            break
        picked.setdefault(item['full_name'], item)
    return sorted(picked.values(), key=lambda value: value['stargazers_count'], reverse=True)


def search(topic, feed, minimum, token, since):
    query = f'topic:{topic} stars:>{minimum}'
    if feed == 'rising':
        query = f'topic:{topic} created:>{since} stars:>{minimum}'
    url = 'https://api.github.com/search/repositories?' + urllib.parse.urlencode({
        'q': query, 'sort': 'stars', 'order': 'desc', 'per_page': PAGE_SIZE,
    })
    request = urllib.request.Request(url, headers={
        'Accept': 'application/vnd.github+json',
        'Authorization': f'Bearer {token}',
        'User-Agent': 'AI-Moa-Public-Cache',
        'X-GitHub-Api-Version': '2022-11-28',
    })
    with urllib.request.urlopen(request, timeout=30) as response:
        items = json.load(response)['items']
    fields = ('full_name', 'html_url', 'stargazers_count', 'description',
              'language', 'topics', 'pushed_at', 'archived', 'license')
    return [{field: item.get(field) for field in fields} for item in items]


def build_cache(token, pause=2.1, previous=None):
    now = datetime.now(timezone.utc)
    since = (now - timedelta(days=30)).date().isoformat()
    feeds = {}
    for feed in ('popular', 'rising'):
        categories = {}
        for name, (topics, popular_minimum, rising_minimum) in CATEGORIES.items():
            minimum = popular_minimum if feed == 'popular' else rising_minimum
            per_topic = []
            for topic in topics:
                per_topic.append(search(topic, feed, minimum, token, since))
                if pause:
                    time.sleep(pause)
            categories[name] = merge_topics(per_topic)
        feeds[feed] = categories
    return {'version': 1, 'generated_at': now.isoformat(), 'feeds': feeds,
            **daily_curation(feeds, previous or {}, now)}


def catalog(feeds):
    return {repo['full_name']: {**repo, 'category': category}
            for categories in feeds.values()
            for category, items in categories.items()
            for repo in items}


def daily_curation(feeds, previous, now):
    today = now.astimezone(KST).date()
    issue = today.isoformat()
    current = catalog(feeds)
    prior = catalog(previous.get('feeds', {}))
    first_seen = previous.get('first_seen', {}).copy()
    if prior:
        prior_date = datetime.fromisoformat(previous['generated_at']).astimezone(KST)
        for name in prior:
            first_seen.setdefault(name, prior_date.date().isoformat())
    for name in current:
        first_seen.setdefault(name, issue)

    archive = {day: picks for day, picks in previous.get('daily', {}).items()
               if (today - timedelta(days=89)).isoformat() <= day <= issue}
    if issue in archive:
        return {'first_seen': first_seen, 'daily': archive}

    excluded = {pick['repo']['full_name'] for day, picks in archive.items()
                if day >= (today - timedelta(days=7)).isoformat() for pick in picks}
    eligible = {name: repo for name, repo in current.items()
                if name not in excluded and not repo.get('archived')}
    picks = []

    def take(names, kind, key, evidence):
        name = max((name for name in names if name in eligible),
                   key=lambda name: (key(name), eligible[name]['stargazers_count'], name),
                   default=None)
        if name is not None:
            picks.append({'kind': kind, 'evidence': evidence(name),
                          'repo': eligible.pop(name)})

    def growth(name):
        return current[name]['stargazers_count'] - prior[name]['stargazers_count']

    # Pick the more constrained sources first so a new repo cannot consume
    # the only candidate with measured growth or a recent update.
    take([name for name in eligible if name in prior and growth(name) > 0],
         'growth', growth, growth)
    popular = catalog({'popular': feeds.get('popular', {})})
    cutoff = now - timedelta(days=2)
    take([name for name, repo in popular.items() if repo.get('pushed_at')
          and datetime.fromisoformat(repo['pushed_at'].replace('Z', '+00:00')) >= cutoff],
         'updated', lambda name: current[name]['stargazers_count'],
         lambda name: current[name]['pushed_at'])
    recent = (today - timedelta(days=13)).isoformat()
    take([name for name in eligible if first_seen[name] >= recent],
         'new', first_seen.__getitem__, first_seen.__getitem__)
    if picks:
        order = {'new': 0, 'growth': 1, 'updated': 2}
        archive[issue] = sorted(picks, key=lambda pick: order[pick['kind']])
    return {'first_seen': first_seen, 'daily': archive}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('output')
    parser.add_argument('--previous', type=argparse.FileType('r', encoding='utf-8'))
    args = parser.parse_args()
    previous = json.load(args.previous) if args.previous else None
    token = os.environ.get('GH_TOKEN', '')
    if not token:
        raise SystemExit('GH_TOKEN is required')
    with open(args.output, 'w', encoding='utf-8') as handle:
        json.dump(build_cache(token, previous=previous), handle, ensure_ascii=False,
                  separators=(',', ':'))


if __name__ == '__main__':
    main()
