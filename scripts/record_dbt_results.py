"""CLI wrapper: python scripts/record_dbt_results.py [--run-date YYYY-MM-DD] [--db PATH]"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ingestion.dbt_results import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
