"""Tests for the host filesystem sandbox applied to the open(2) syscall."""

import os
from unittest.mock import Mock, patch

import pytest

from interpreter._src.bridges.syscall import Syscall


def _make_syscall(open_root=None):
    scl = object.__new__(Syscall)
    scl.memory = Mock()
    scl.registers = Mock()
    scl.lib = Mock()
    scl.lib.sys_open.return_value = 7
    if open_root is not None:
        scl.open_root = str(open_root)
    return scl


def _write_path(memory, raw: bytes) -> None:
    store = {}

    def read_bytes(addr, size):
        return bytes(store.get(addr + i, 0) for i in range(size))

    for i, b in enumerate(raw):
        store[0x3000 + i] = b
    memory.read_bytes.side_effect = read_bytes


@pytest.fixture
def root(tmp_path):
    sandbox = tmp_path / "sandbox"
    sandbox.mkdir()
    return sandbox


def test_relative_path_inside_root_is_resolved_and_opened(root):
    scl = _make_syscall(root)
    _write_path(scl.memory, b"file.txt\x00")

    assert scl.open(0x3000, 0, 0) == 7

    called_path = scl.lib.sys_open.call_args[0][0]
    assert called_path == os.fsencode(str(root / "file.txt"))


def test_absolute_path_inside_root_is_allowed(root):
    scl = _make_syscall(root)
    target = root / "nested" / "file.txt"
    _write_path(scl.memory, os.fsencode(target) + b"\x00")

    assert scl.open(0x3000, 0, 0) == 7

    called_path = scl.lib.sys_open.call_args[0][0]
    assert called_path == os.fsencode(str(target))


def test_parent_traversal_outside_root_is_rejected(root):
    scl = _make_syscall(root)
    _write_path(scl.memory, b"../outside.txt\x00")

    assert scl.open(0x3000, 0, 0) == -1
    scl.lib.sys_open.assert_not_called()


def test_absolute_path_outside_root_is_rejected(root, tmp_path):
    scl = _make_syscall(root)
    outside = tmp_path / "outside.txt"
    _write_path(scl.memory, os.fsencode(outside) + b"\x00")

    assert scl.open(0x3000, 0, 0) == -1
    scl.lib.sys_open.assert_not_called()


def test_sibling_prefix_path_is_rejected(root, tmp_path):
    sibling = tmp_path / "sandbox-escape"
    sibling.mkdir()
    scl = _make_syscall(root)
    _write_path(scl.memory, os.fsencode(sibling / "file.txt") + b"\x00")

    assert scl.open(0x3000, 0, 0) == -1
    scl.lib.sys_open.assert_not_called()


def test_symlink_escaping_root_is_rejected(root, tmp_path):
    outside = tmp_path / "secret.txt"
    outside.write_text("secret", encoding="utf-8")
    link = root / "link.txt"
    link.symlink_to(outside)
    scl = _make_syscall(root)
    _write_path(scl.memory, b"link.txt\x00")

    assert scl.open(0x3000, 0, 0) == -1
    scl.lib.sys_open.assert_not_called()


def test_symlink_inside_root_is_allowed(root):
    target = root / "target.txt"
    target.write_text("ok", encoding="utf-8")
    link = root / "link.txt"
    link.symlink_to(target)
    scl = _make_syscall(root)
    _write_path(scl.memory, b"link.txt\x00")

    assert scl.open(0x3000, 0, 0) == 7
    assert scl.lib.sys_open.call_args[0][0] == os.fsencode(str(target))


def test_empty_path_is_rejected(root):
    scl = _make_syscall(root)
    _write_path(scl.memory, b"\x00")

    assert scl.open(0x3000, 0, 0) == -1
    scl.lib.sys_open.assert_not_called()


def test_default_root_is_current_working_directory(root, monkeypatch):
    monkeypatch.chdir(root)
    scl = _make_syscall()  # no explicit open_root -> falls back to cwd
    _write_path(scl.memory, b"file.txt\x00")

    assert scl.open(0x3000, 0, 0) == 7
    assert scl.lib.sys_open.call_args[0][0] == os.fsencode(
        str(root.resolve() / "file.txt")
    )


def test_constructor_sets_explicit_open_root(root):
    with patch("ctypes.CDLL", return_value=Mock()):
        scl = Syscall(Mock(), Mock(), open_root=root)

    assert scl.open_root == os.path.realpath(root)


def test_constructor_defaults_open_root_to_cwd(root, monkeypatch):
    monkeypatch.chdir(root)
    with patch("ctypes.CDLL", return_value=Mock()):
        scl = Syscall(Mock(), Mock())

    assert scl.open_root == os.path.realpath(root)
