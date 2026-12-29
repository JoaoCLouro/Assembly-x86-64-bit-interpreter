; Comment-parsing and write() syscall test: write(1, msg, 10) to stdout,
; then exit(0). The semicolon inside the quoted msg string must be kept.
;
; Expected behavior:
;   - stdout receives exactly "hi; hello\n" (10 bytes)
;   - rax = 10 immediately after the write syscall (bytes written);
;     r8 preserves that return value before the exit syscall clobbers rax
;   - process exits via the exit syscall with guest status 0
;   - 'exit_code' (.data, 1 byte) holds 60, the exit syscall number;
;     mov rax, [exit_code] infers size 8 from rax (assembly_specs.md 5.3)
;
; NOTE: 'exit' itself is NOT usable as a label/variable name here - the
; parser treats it as already in use (reserved), so 'exit_code' is used
; instead.

section .data
    msg: db "hi; hello", 0x0a
    msg_len equ: 10
    exit_code: db 60

section .text
    global _start

_start:
    mov rax, 1          ; sys_write
    mov rdi, 1          ; fd = stdout
    mov rsi, msg
    mov rdx, msg_len
    syscall             ; rax now holds bytes written (expect 10)

    mov r8, rax         ; preserve write() return value before exit clobbers rax

    mov rax, [exit_code] ; exit syscall number, size inferred as 8 bytes from rax
    xor rdi, rdi
    syscall
