"""
conftest.py
===========
Adds FULL_CODE/ to sys.path so that all packages (preprocessing, ml,
safety_engine, etc.) are importable in pytest without installation.
"""
import sys
from pathlib import Path

# FULL_CODE directory
_FC = Path(__file__).resolve().parent
if str(_FC) not in sys.path:
    sys.path.insert(0, str(_FC))
