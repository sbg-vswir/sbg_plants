# Configuration file for the Sphinx documentation builder.
#
# For the full list of built-in configuration values, see the documentation:
# https://www.sphinx-doc.org/en/master/usage/configuration.html

# -- Project information -----------------------------------------------------
# https://www.sphinx-doc.org/en/master/usage/configuration.html#project-information

project = 'SBG Plants'
copyright = '2025–2026, the VSWIR-PLANTS team'
author = 'the VSWIR-PLANTS team'

# -- General configuration ---------------------------------------------------
# https://www.sphinx-doc.org/en/master/usage/configuration.html#general-configuration

extensions = [
    'sphinx_rtd_theme',
    'nbsphinx',
    'myst_parser'
]


templates_path = ['_templates']
exclude_patterns = []



# -- Options for HTML output -------------------------------------------------
# https://www.sphinx-doc.org/en/master/usage/configuration.html#options-for-html-output

html_theme = 'sphinx_rtd_theme'

html_static_path = ['_static']

# -- Pages generated from docs/data_dictionary/*.yaml -------------------------
import sys
from pathlib import Path

_dd = Path(__file__).resolve().parent.parent / 'data_dictionary'
sys.path.insert(0, str(_dd))
import generate_pages  # noqa: E402

generate_pages.write_pages(Path(__file__).resolve().parent)
html_static_path += ['../data_dictionary/static']
html_css_files = ['dictionary.css']
myst_heading_anchors = 3
