"""Paths and settings shared by the long-term code."""
import logging
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
OUTPUT_DIR = Path(os.getenv("LONGTERM_OUTPUT", BASE_DIR / "output"))
COMPANY_CACHE = Path(os.getenv("COMPANY_CACHE", BASE_DIR / "cache" / "company.json"))
YF_SUFFIX = ".NS"
REQUEST_TIMEOUT = 15

log = logging.getLogger("longterm")
