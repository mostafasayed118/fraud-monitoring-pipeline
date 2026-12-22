#!/usr/bin/env python3
"""Step 2 thin slice entry point, kept working: days 1-3 of the same
pipeline that step 3 generalizes to days 1-30. See run_batch.py."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_batch

if __name__ == "__main__":
    if "--days" not in sys.argv:
        sys.argv += ["--days", "3"]
    run_batch.main()
