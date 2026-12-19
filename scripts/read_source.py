"""Isolated worker for one known source. No arbitrary URL or file input."""

import json
import sys

from update import read_once

if __name__ == "__main__":
    print(json.dumps(read_once(sys.argv[1], float(sys.argv[2])), allow_nan=False))
