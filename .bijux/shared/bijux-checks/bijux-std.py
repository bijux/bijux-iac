#!/usr/bin/env python3
"""Run the registration-free standards interface from a reviewed source checkout."""
import json
import sys

sys.dont_write_bytecode = True
if sys.version_info < (3, 11):
    print(json.dumps({'schema': 1, 'status': 'blocked', 'error': 'Python >=3.11 is required'}))
    raise SystemExit(2)

from consumer.cli import main

if __name__ == '__main__':
    raise SystemExit(main())
