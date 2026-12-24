#!/usr/bin/env python3
"""rm_catastrophe_guard.py is replaced by rm_guard.py. This forwarder goes in the next release."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hooklib import forward  # noqa: E402

forward("rm_catastrophe_guard", "rm_guard")
