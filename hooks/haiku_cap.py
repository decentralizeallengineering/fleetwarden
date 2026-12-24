#!/usr/bin/env python3
"""haiku_cap.py is replaced by worker_cap.py. This forwarder goes in the next release."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hooklib import forward  # noqa: E402

os.environ["WORKER_CAPS"] = "none"  # the Haiku cap alone, as before
forward("haiku_cap", "worker_cap")
