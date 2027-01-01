"""Lets the tests import the `app` package when pytest runs from the backend folder."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# no database in the tests: the monthly limit is switched on only by the tests about it
os.environ["MONTHLY_COST_LIMIT_INR"] = "0"
