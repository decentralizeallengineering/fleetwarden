#!/usr/bin/env python3
"""protected_dir_guard.py is replaced by protected_set_guard.py. This forwarder goes in the next release."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hooklib import forward  # noqa: E402

forward("protected_dir_guard", "protected_set_guard")
