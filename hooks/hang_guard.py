#!/usr/bin/env python3
"""hang_guard.py is replaced by wait_guard.py. This forwarder goes in the next release."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hooklib import forward  # noqa: E402

forward("hang_guard", "wait_guard")
