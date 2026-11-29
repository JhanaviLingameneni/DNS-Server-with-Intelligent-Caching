import os
import sys

sys.path.insert(0, os.path.abspath("../.."))

project = "DNS Server with Intelligent Caching"
author = "CSCI 651 Project Team"
copyright = "2026, CSCI 651 Project Team"
release = "1.0"

extensions = [
    "sphinx.ext.autodoc",
    "sphinx.ext.napoleon",
    "sphinx.ext.viewcode",
]

autodoc_default_options = {
    "members": True,
    "undoc-members": True,
    "private-members": True,
    "member-order": "bysource",
    "show-inheritance": True,
}

exclude_patterns = []
html_theme = "alabaster"
