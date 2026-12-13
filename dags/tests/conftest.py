import sys
from pathlib import Path

# Airflow puts the dags folder on sys.path; mirror that for pytest.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
