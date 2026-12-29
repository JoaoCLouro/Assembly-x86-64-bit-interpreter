"""Integration test for comment parsing with a semicolon inside a string literal.

The guest writes "hi; hello\n" (10 bytes) via the write syscall and exits with
status 0. The semicolon inside the quoted string must not be treated as a
comment. See tests/asm_files/comment_parsing.asm.
"""

import pytest

from interpreter._paths import LIBS_PRESENT

pytestmark = pytest.mark.skipif(
    not LIBS_PRESENT, reason="libreg.so / libmmu.so not built"
)


def test_comment_parsing_preserves_semicolon_in_string(run_asm):
    result = run_asm("comment_parsing.asm")

    assert result.program_output == "hi; hello\n"
    assert result.registers["r8"] == 10
    assert result.returncode == 0
