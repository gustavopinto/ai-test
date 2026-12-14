#!/usr/bin/env python3
"""gen_sparklines.py — Regenerate commit-activity sparklines (figs/activity_P*.png).

Reads commit counts per month directly from git (no cached data), so it is fully
reproducible from the repos. Requires matplotlib on the host.

Usage: python3 scripts/gen_sparklines.py [workspace_dir]
"""
import subprocess, sys, os
from collections import defaultdict

WS = sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser('~/workspace')
HERE = os.path.dirname(os.path.abspath(__file__))
# this script lives in <artifact-root>/scripts/meta/
FIG = os.path.join(os.path.dirname(os.path.dirname(HERE)), 'figs')
os.makedirs(FIG, exist_ok=True)

# Each repository is expected at <workspace>/P1 ... <workspace>/P8 (see README).
PROJECTS = ['P1', 'P2', 'P3', 'P4', 'P5', 'P6', 'P7', 'P8']
PIDS = ['P1', 'P2', 'P3', 'P4', 'P5', 'P6', 'P7', 'P8']

def monthly_commits(repo):
    out = subprocess.run(['git', '-C', repo, 'log', '--all', '--format=%ad',
                          '--date=format:%Y-%m'], capture_output=True, text=True).stdout
    counts = defaultdict(int)
    for line in out.splitlines():
        if line.strip():
            counts[line.strip()] += 1
    return sorted(counts.items())

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from datetime import datetime

for pid, proj in zip(PIDS, PROJECTS):
    repo = os.path.join(WS, proj)
    pts = monthly_commits(repo)
    if not pts:
        print(f'{pid}: no commits')
        continue
    xs = [datetime.strptime(m, '%Y-%m') for m, _ in pts]
    ys = [c for _, c in pts]
    fig, ax = plt.subplots(figsize=(1.6, 0.55), dpi=150)
    ax.plot(xs, ys, color='#1f77b4', linewidth=1.0, solid_capstyle='round')
    ax.fill_between(xs, ys, color='#1f77b4', alpha=0.15)
    ax.set_xticks([]); ax.set_yticks([])
    for s in ax.spines.values():
        s.set_visible(False)
    ax.margins(x=0.02, y=0.1)
    plt.tight_layout(pad=0.1)
    out = os.path.join(FIG, f'activity_{pid}.png')
    plt.savefig(out, transparent=True, bbox_inches='tight', pad_inches=0.01)
    plt.close()
    print(f'{pid}: {len(pts)} months -> {out}')
print('done')
