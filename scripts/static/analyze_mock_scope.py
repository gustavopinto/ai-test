#!/usr/bin/env python3
"""analyze_mock_scope.py — Classify mock targets by what they replace (AST).

Not all mocks are equal. We classify each patch/mock target into three levels
of "verification risk", from safest to most suspicious:

  external    — a third-party or I/O dependency (httpx, redis, sqlalchemy,
                openai, boto3, datetime, os, random, ...). Mocking these is
                legitimate isolation of non-deterministic/slow/paid boundaries.
  infra       — the project's own config, logging, DB session, or storage
                adapter (settings, logger, *_storage, get_*_session,
                event_bus). Mocking these isolates plumbing, not behavior.
  logic       — the project's own business-logic module or function (the code
                under test or a sibling use-case). Mocking these is suspicious:
                it may replace the behavior the test should verify (mirror test).

Usage: python3 scripts/analyze_mock_scope.py <test-dir>...
"""
import ast, sys, os, re

EXTERNAL_HINTS = (
    'httpx', 'redis', 'sqlalchemy', 'openai', 'anthropic', 'boto3', 'boto',
    'datetime', 'os.', 'random', 'time.', 'socket', 'requests', 'aiohttp',
    'aio_pika', 'kafka', 'confluent', 'pydantic', 'asyncio', 'uuid', 'logging',
    'datadog', 'ddtrace', 'statsd', 'fastapi', 'starlette', 'http', 'email',
    'smtplib', 'subprocess', 'shutil', 'tempfile', 'pathlib',
)

INFRA_HINTS = (
    'settings', 'logger', 'config', 'storage', 'session', 'event_bus',
    'event_listeners', 'metrics', 'getenv', 'environment', 'startup', 'workers',
    'initialize_', 'create_pool', 'pool', 'cache', 'flagr', 'feature_flag',
)

def classify(target):
    if any(h in target for h in EXTERNAL_HINTS):
        return 'external'
    if any(h in target for h in INFRA_HINTS):
        return 'infra'
    # project's own module not matched above -> business logic
    return 'logic'


def analyze(root):
    targets = set()
    for dp, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in ('__pycache__', '.venv', 'node_modules', '.git')]
        for fn in files:
            if not (fn.startswith('test_') and fn.endswith('.py')):
                continue
            try:
                src = open(os.path.join(dp, fn)).read()
            except Exception:
                continue
            for m in re.finditer(r'(?:patch|patch\.object|mocker\.patch|monkeypatch\.setattr)\s*\(\s*["\']([^"\']+)["\']', src):
                targets.add(m.group(1))
    from collections import Counter
    c = Counter(classify(t) for t in targets)
    n = len(targets)
    name = os.path.basename(root.rstrip('/'))
    print(f"{name}: total_patch_targets={n}")
    for cat in ('external', 'infra', 'logic'):
        k = c.get(cat, 0)
        print(f"  {cat:10s}: {k:4d} ({k/n*100:.0f}%)" if n else f"  {cat}: 0")

if __name__ == '__main__':
    for r in sys.argv[1:]:
        analyze(r)
