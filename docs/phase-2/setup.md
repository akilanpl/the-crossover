# Phase 2 — Local Setup and Test Commands

Prerequisites: Python 3.9+ standard library only. No install step, no
network access, no credentials, no AWS account.

```bash
python3 -B -m unittest discover -s tests -v   # full suite (Phase 1 + Phase 2)
python3 -B -m unittest discover -s tests -p 'test_quota.py' -v
python3 -B -c "import ast,glob; [ast.parse(open(f).read(), f) for f in \
  glob.glob('crossover/*.py') + glob.glob('tests/test_*.py')]; print('syntax-ok')"
```

Use `PYTHONDONTWRITEBYTECODE=1` if the sandbox blocks cache writes.
All Phase 2 tests are offline (mocks, synthetic fixtures, in-memory
adapters); the security family additionally scans the application for
network/credential/cloud imports. Expected result: 150 tests, OK.
