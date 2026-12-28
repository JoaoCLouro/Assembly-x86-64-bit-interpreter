"""Tests for default cache directory isolation and writability."""

import os
import subprocess
import sys

from interpreter import _paths


def test_default_cache_dir_is_outside_package_tree():
    package_dir = os.path.abspath(_paths.PACKAGE_DIR)
    cache_dir = os.path.abspath(_paths.CACHE_DIR)

    assert os.path.commonpath([package_dir, cache_dir]) != package_dir


def test_default_cache_dir_exists_and_is_writable():
    assert os.path.isdir(_paths.CACHE_DIR)
    assert os.access(_paths.CACHE_DIR, os.W_OK)


def test_default_cache_dir_is_per_process():
    code = "from interpreter import _paths; print(_paths.CACHE_DIR)"
    first = subprocess.check_output([sys.executable, "-c", code], text=True).strip()
    second = subprocess.check_output([sys.executable, "-c", code], text=True).strip()

    assert first != second
