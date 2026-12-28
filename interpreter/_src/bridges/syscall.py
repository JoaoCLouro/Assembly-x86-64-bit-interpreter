import ctypes
import os
import sys
from collections.abc import Callable
from enum import Enum
from typing import NoReturn

from interpreter._paths import LIBSCL_PATH

from ..bridges.data_memory import Data_Memory
from ..bridges.register_manager import Registers_Interface


class SyscallSignal(Enum):
    """Control-flow outcomes that are distinct from guest-visible return values."""

    UNKNOWN = "unknown"


class Syscall:
    """
    Resolves and executes syscalls triggered during instruction execution.
    Called from the control_unit via the `syscall()` entry point, which reads
    the syscall number and arguments straight from the register bridge, then
    dispatches to the matching handler.\n
    Handlers that move data (read/write/open/getrandom) go through the
    Data_Memory bridge to translate simulated addresses into real bytes, then
    hand those bytes to the compiled C module (libscl.so) which performs the
    actual operation. The C module has no notion of virtual addresses or
    paging — it only ever sees plain byte buffers and real fds.\n
    Syscall numbers follow the real x86-64 Linux ABI so that assembly written
    against standard syscall conventions works unmodified.

    :param registers: Register bridge used to read syscall number/arguments
    :type registers: Registers_Interface
    :param memory: Memory bridge used to translate simulated addresses to/from bytes
    :type memory: Data_Memory
    :param open_root: Directory that open(2) paths are confined to (defaults to the current working directory)
    :type open_root: str | os.PathLike[str] | None
    """

    # Simulated file descriptors always available
    STDIN: int = 0
    STDOUT: int = 1
    STDERR: int = 2

    # Real x86-64 Linux syscall numbers (see /usr/include/asm-generic/unistd.h
    # or arch/x86/entry/syscalls/syscall_64.tbl)
    SYS_READ: int = 0
    SYS_WRITE: int = 1
    SYS_OPEN: int = 2
    SYS_CLOSE: int = 3
    SYS_EXIT: int = 60
    SYS_GETRANDOM: int = 318

    # Max bytes read at once for a NUL-terminated path string pulled from
    # simulated memory (open() needs a path but has no length argument).
    MAX_PATH_LEN: int = 4096

    # Safety cap for guest-controlled I/O buffer sizes (read/write/getrandom).
    # Without a bound, a guest request like rdx = 10**12 makes Python allocate
    # an arbitrary host buffer via (ctypes.c_uint8 * size)().
    MAX_IO_SIZE: int = 1 << 20  # 1 MiB

    __slots__ = ["lib", "memory", "on_write", "open_root", "registers"]

    def __init__(
        self,
        registers: Registers_Interface,
        memory: Data_Memory,
        open_root: str | os.PathLike[str] | None = None,
    ):
        self.registers = registers
        self.memory = memory
        self.on_write: Callable[[int, bytes], int] | None = None
        self.open_root: str = os.path.realpath(
            os.fspath(open_root) if open_root is not None else os.getcwd()
        )

        # C lib initializer
        # lib/ lives at the project root, one directory up from this file (bridges/)
        _base_dir = os.path.dirname(os.path.abspath(__file__))
        _project_root = os.path.dirname(_base_dir)
        _lib_path = LIBSCL_PATH
        self.lib = ctypes.CDLL(_lib_path)

        # Setup C types as usable types in python
        # Matches execution/include/syscall.h
        self.lib.sys_read.argtypes = [
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_uint8),
            ctypes.c_size_t,
        ]
        self.lib.sys_read.restype = ctypes.c_int64

        self.lib.sys_write.argtypes = [
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_uint8),
            ctypes.c_size_t,
        ]
        self.lib.sys_write.restype = ctypes.c_int64

        self.lib.sys_open.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_int]
        self.lib.sys_open.restype = ctypes.c_int64

        self.lib.sys_close.argtypes = [ctypes.c_int]
        self.lib.sys_close.restype = ctypes.c_int64

        self.lib.sys_getrandom.argtypes = [
            ctypes.POINTER(ctypes.c_uint8),
            ctypes.c_size_t,
        ]
        self.lib.sys_getrandom.restype = ctypes.c_int64

    def syscall(self) -> int | SyscallSignal:
        """
        Main entry point called from the control unit when a syscall
        instruction is executed. Reads the syscall number from rax and its
        arguments from rdi/rsi/rdx, then dispatches to the matching handler.
        Handler return values (including negative error codes such as -1) are
        written back into rax and returned as plain integers.

        :return: Handler result for normal syscalls, or a SyscallSignal for
            control-flow outcomes that must not be confused with guest data.
        :rtype: int | SyscallSignal
        """
        code: int = self.registers.read_reg("rax")
        rdi: int = self.registers.read_reg("rdi")
        rsi: int = self.registers.read_reg("rsi")
        rdx: int = self.registers.read_reg("rdx")

        result: int | None = None
        result_changed: bool = False

        match code:
            case self.SYS_READ:
                result = self.read(rdi, rsi, rdx)
                result_changed = True
            case self.SYS_WRITE:
                result = self.write(rdi, rsi, rdx)
                result_changed = True
            case self.SYS_OPEN:
                result = self.open(rdi, rsi, rdx)
                result_changed = True
            case self.SYS_CLOSE:
                result = self.close(rdi)
                result_changed = True
            case self.SYS_GETRANDOM:
                result = self.getrandom(rdi, rsi)
                result_changed = True
            case self.SYS_EXIT:
                self.exit()
            case _:
                return SyscallSignal.UNKNOWN

        if result_changed:
            self.registers.write_reg("rax", result, signed=True)
            return result  # type: ignore[return-value]
        return 0

    def exit(self) -> NoReturn:
        """
        Terminates execution with the guest-supplied exit status in rdi.
        Only the low 8 bits are kept, matching POSIX host process exit
        status semantics.
        """
        status: int = self.registers.read_reg("rdi") & 0xFF
        sys.exit(status)

    def read(self, fd: int, addr: int, size: int) -> int:
        """
        Reads up to `size` bytes from the real stream/file mapped to `fd`
        (0/1/2 or a real fd from open()) and writes the result into
        simulated memory at `addr`.

        :param fd: File descriptor (0/1/2, or a real fd from open())
        :type fd: int
        :param addr: Simulated memory address to write the read bytes into
        :type addr: int
        :param size: Number of bytes to read
        :type size: int
        :return: Number of bytes actually read, or -1 on error/unknown fd
        :rtype: int
        """
        if not self._valid_io_size(size):
            return -1

        buffer = (ctypes.c_uint8 * size)()
        read_count = self.lib.sys_read(fd, buffer, size)

        # (-1) error reported
        if read_count <= 0:
            return read_count

        data = bytes(buffer[:read_count])
        # Pad to the requested size so write_bytes' size check is satisfied;
        # only the first read_count bytes are meaningful.
        if len(data) < size:
            data = data.ljust(size, b"\x00")
        self.memory.write_bytes(addr, data, size)
        return read_count

    def write(self, fd: int, addr: int, size: int) -> int:
        """
        Reads `size` bytes from simulated memory at `addr` and writes them to
        the real stream/file mapped to `fd` (0/1/2 or a real fd from open()).

        :param fd: File descriptor (0/1/2, or a real fd from open())
        :type fd: int
        :param addr: Simulated memory address to read the bytes from
        :type addr: int
        :param size: Number of bytes to write
        :type size: int
        :return: Number of bytes actually written, or -1 on error/unknown fd
        :rtype: int
        """
        if not self._valid_io_size(size):
            return -1

        data = self.memory.read_bytes(addr, size)
        on_write: Callable[[int, bytes], int] | None = getattr(self, "on_write", None)
        if fd in (self.STDOUT, self.STDERR) and on_write is not None:
            return on_write(fd, data[:size])

        buffer = (ctypes.c_uint8 * size).from_buffer_copy(data)
        return self.lib.sys_write(fd, buffer, size)

    def open(self, path_addr: int, flags: int, mode: int) -> int:
        """
        Opens a real host file within the configured sandbox root. The path is
        read as a NUL-terminated string out of simulated memory starting at
        `path_addr`, resolved relative to the sandbox root, and rejected if it
        escapes that root (via `..`, an absolute path, or a symlink).

        :param path_addr: Simulated memory address of the NUL-terminated path string
        :type path_addr: int
        :param flags: Real O_* flags (O_RDONLY, O_WRONLY, O_CREAT, ...)
        :type flags: int
        :param mode: Permission bits used only when O_CREAT is set (e.g. 0o644)
        :type mode: int
        :return: A real file descriptor (>= 0) on success, or -1 on error or rejected path
        :rtype: int
        """
        path_bytes = self._read_c_string(path_addr)
        resolved_path = self._resolve_open_path(path_bytes)
        if resolved_path is None:
            return -1
        fd = self.lib.sys_open(resolved_path, flags, mode)
        return fd

    def _resolve_open_path(self, path_bytes: bytes) -> bytes | None:
        """
        Resolves a guest-supplied path inside the sandbox root. Returns the
        canonical path as bytes, or None if the path is empty or resolves
        outside the root.
        """
        if not path_bytes:
            return None
        try:
            path = os.fsdecode(path_bytes)
            root = os.path.realpath(
                os.fspath(getattr(self, "open_root", None) or os.getcwd())
            )
            candidate = path if os.path.isabs(path) else os.path.join(root, path)
            resolved = os.path.realpath(candidate)
            if os.path.commonpath([root, resolved]) != root:
                return None
        except (OSError, ValueError, TypeError):
            return None
        return os.fsencode(resolved)

    def close(self, fd: int) -> int:
        """
        Closes a real host file descriptor previously returned by open().
        Refuses to close fd 0/1/2.

        :param fd: File descriptor to close
        :type fd: int
        :return: 0 on success, or -1 on error
        :rtype: int
        """
        return self.lib.sys_close(fd)

    def getrandom(self, addr: int, size: int) -> int:
        """
        Fills simulated memory at `addr` with `size` random bytes sourced
        from the host CSPRNG.

        :param addr: Simulated memory address to write random bytes into
        :type addr: int
        :param size: Number of random bytes requested
        :type size: int
        :return: Number of random bytes actually written, or -1 on error
        :rtype: int
        """
        if not self._valid_io_size(size):
            return -1

        buffer = (ctypes.c_uint8 * size)()
        got = self.lib.sys_getrandom(buffer, size)

        # (-1) error reported
        if got <= 0:
            return got

        data = bytes(buffer[:got])
        if len(data) < size:
            data = data.ljust(size, b"\x00")
        self.memory.write_bytes(addr, data, size)
        return got

    @classmethod
    def _valid_io_size(cls, size: int) -> bool:
        """Rejects negative or excessively large guest-controlled I/O sizes."""
        return 0 <= size <= cls.MAX_IO_SIZE

    def _read_c_string(self, addr: int, max_len: int = MAX_PATH_LEN) -> bytes:
        """
        Reads a NUL-terminated byte string out of simulated memory one byte
        at a time, stopping at the first NUL or after `max_len` bytes.

        :param addr: Simulated memory address of the string's first byte
        :type addr: int
        :param max_len: Safety cap on how many bytes to scan before giving up
        :type max_len: int
        :return: The string's bytes, NOT including the terminating NUL
        :rtype: bytes
        """
        result = bytearray()
        for offset in range(max_len):
            byte = self.memory.read_bytes(addr + offset, 1)
            if byte == b"\x00":
                break
            result.extend(byte)
        return bytes(result)
