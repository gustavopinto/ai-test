#!/usr/bin/env python3
"""collect_repo_meta.py — Team size, commits, AI trailers, and agent evidence.

Reproduces the per-repo metadata that feeds Table 1 and the inclusion
criterion, directly from git and the committed agent files (no external data).

Outputs per repo:
  commits, distinct_authors (by email), top-author share, first/last commit,
  lifetime days, commits/month, co-authored trailers, agent files present
  (.claude/ dir, CLAUDE.md, AGENTS.md).

Usage: python3 scripts/collect_repo_meta.py <repo-path>...
"""
import subprocess, sys, os
from datetime import datetime

def git(repo, *args):
    return subprocess.run(['git', '-C', repo] + list(args),
                          capture_output=True, text=True, errors='replace').stdout.strip()

def main(repo):
    name = repo.rstrip('/').split('/')[-1]

    commits = int(git(repo, 'rev-list', '--count', '--all') or 0)

    # distinct authors by email
    emails = git(repo, 'log', '--all', '--format=%ae').splitlines()
    distinct = len(set(e for e in emails if e))

    # top author share (by name)
    names = git(repo, 'log', '--all', '--format=%an').splitlines()
    from collections import Counter
    c = Counter(names)
    top_share = (c.most_common(1)[0][1] / commits * 100) if commits else 0

    first = git(repo, 'log', '--all', '--reverse', '--format=%ad', '--date=short').splitlines()
    last = git(repo, 'log', '--all', '--format=%ad', '--date=short').splitlines()
    f, l = (first[0] if first else ''), (last[0] if last else '')
    days = 0
    if f and l:
        days = (datetime.strptime(l, '%Y-%m-%d') - datetime.strptime(f, '%Y-%m-%d')).days
    cpm = (commits / days * 30) if days else 0

    coauth = sum(1 for b in git(repo, 'log', '--all', '--format=%B').split('\n')
                 if 'co-authored-by' in b.lower())

    agent = []
    if os.path.isdir(os.path.join(repo, '.claude')):
        agent.append('.claude/')
    if os.path.isfile(os.path.join(repo, 'CLAUDE.md')):
        agent.append('CLAUDE.md')
    if os.path.isfile(os.path.join(repo, 'AGENTS.md')):
        agent.append('AGENTS.md')

    print(f"{name}: commits={commits}, authors={distinct}, top_share={top_share:.0f}%, "
          f"days={days}, commits/mo={cpm:.0f}, coauth={coauth}, agent={','.join(agent)}")


if __name__ == '__main__':
    for r in sys.argv[1:]:
        main(r)
