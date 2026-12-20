section .text
global _start

_start:
    ; Clear all 5 flags (res = 1 -> odd parity, non-zero, positive; OR clears OF/CF)
    mov rax, 1
    or rax, 0       ; FLAGS: (none)

    ; 1. OF only: INT64_MIN - 2 = 0x7FFFFFFFFFFFFFFE (no borrow, low byte 0xFE = 7 ones)
    mov rax, 1
    shl rax, 63     ; prep: rax = 0x8000000000000000 (temporarily sets S, P)
    sub rax, 2      ; FLAGS: O

    ; 2. SF only: -2 (low byte 0xFE = 7 ones -> PF=0; OR clears OF/CF)
    mov rax, -2
    or rax, 0       ; FLAGS: S

    ; 3. ZF (+ PF): 0 always sets PF=1 too (0 has zero 1-bits, which is even)
    xor rax, rax    ; FLAGS: Z  P

    ; 4. PF only: 3 = 0b11 (2 ones -> even parity; OR clears OF/CF)
    mov rax, 3
    or rax, 0       ; FLAGS: P

    ; 5. CF only: 0xFFFFFFFFFFFFFFFF + 2 = 1 (unsigned carry, signed -1 + 2 = 1 -> OF=0)
    mov rax, -1
    add rax, 2      ; FLAGS: C

    ; Clear all 5 flags again
    mov rax, 1
    or rax, 0       ; FLAGS: (none)

    ; Exit
    mov rax, 60
    mov rdi, 0
    syscall
