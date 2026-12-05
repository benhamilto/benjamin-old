; The fixed part of every executable written by bootstrap/benjaminelf.benjamin:
; the ELF header, the program headers, the start-up code, the run-time
; routines and the eight (plus two) 16-byte code blocks.
;
; This file is DOCUMENTATION and a cross-check. bootstrap/build_benjaminelf.py
; carries the assembled bytes as a constant, so building the toolchain does not
; need nasm. tests/test_native.py (and `build_benjaminelf.py --check-asm`)
; assemble this file and compare the bytes with that constant.
;
;     nasm -f bin bootstrap/elfruntime.asm -o runtime.bin
;
; Layout of runtime.bin:  [0, BLOCKS_OFF)  prefix: headers, start-up, routines
;                         [BLOCKS_OFF, +160) the ten block templates, in tag order
; The compiler writes the prefix once, then one template per command, then the
; "end" template.
;
; Registers while the program runs:
;   rbx  tape pointer (an absolute address; only ebx is used, the tape is below 4 GiB)
;   rbp  address of `err`   (called by < and > when the pointer leaves the tape)
;   r12  address of `out`   (called by .)
;   r13  address of `inp`   (called by ,)
;   r14  number of bytes waiting in the output buffer
;   r15  address of `quit`  (jumped to by the end block)
; rax, rcx, rdx, rsi, rdi and r11 are scratch (syscalls clobber rcx and r11).

bits 64
org 0x400000

TAPE       equ 0x5000000            ; 30000-byte tape, page aligned
TAPE_END   equ TAPE + 30000
OUTBUF     equ 0x5010000            ; 64 KiB output buffer
OUTSZ      equ 0x10000
CODE_END   equ 0x400000 + CODE_SIZE
BSS_SIZE   equ 0x20000              ; tape + buffer, as one zero-filled segment
CODE_SIZE  equ 0x4000000            ; 64 MiB: p_filesz == p_memsz of the code segment
BLOCKS     equ 0x400000 + 0x300     ; where the first command block goes
BLOCKS_OFF equ BLOCKS - 0x400000

; Block tags (the byte at offset 15 of every block, inside a NOP's displacement).
; 1..8 are the position of the capital letter in "benjamin".
TAG_BEGIN equ 1    ; Benjamin  [
TAG_END   equ 2    ; bEnjamin  ]
TAG_RIGHT equ 3    ; beNjamin  >
TAG_LEFT  equ 4    ; benJamin  <
TAG_INC   equ 5    ; benjAmin  +
TAG_DEC   equ 6    ; benjaMin  -
TAG_OUT   equ 7    ; benjamIn  .
TAG_IN    equ 8    ; benjamiN  ,
TAG_BAD   equ 9    ; a word with no capital or several
TAG_STOP  equ 0xff ; end of the program

ehdr:
    db 0x7f, 'ELF', 2, 1, 1, 0          ; 64-bit, little endian, version 1, System V
    times 8 db 0
    dw 2                                ; ET_EXEC
    dw 0x3e                             ; x86-64
    dd 1
    dq entry                            ; e_entry
    dq phdr - ehdr                      ; e_phoff
    dq 0                                ; e_shoff
    dd 0                                ; e_flags
    dw 64, 56, 2, 64, 0, 0              ; ehsize, phentsize, phnum, shentsize, shnum, shstrndx
phdr:
    ; The code segment: read, write, execute (the start-up code patches the
    ; loop jumps in place). It claims CODE_SIZE bytes from the file although
    ; the file is shorter; see bootstrap/README.md for why that is valid.
    dd 1, 7                             ; PT_LOAD, RWX
    dq 0, 0x400000, 0x400000
    dq CODE_SIZE, CODE_SIZE, 0x1000     ; filesz == memsz: the loader zeroes nothing
    ; The data segment: nothing in the file, BSS_SIZE zero bytes in memory.
    dd 1, 6                             ; PT_LOAD, RW
    dq 0, TAPE, TAPE
    dq 0, BSS_SIZE, 0x1000

; ---------------------------------------------------------------- start-up
; Walk the blocks once. For each Benjamin (tag 1) push its address; for each
; bEnjamin (tag 2) pop the matching Benjamin and patch both rel32 fields:
;   Benjamin: jz  to the block after the bEnjamin
;   bEnjamin: jnz to the block after the Benjamin
; A bad word, a bEnjamin with nothing to pop, or Benjamins left over at the end
; print a message and exit 1 before anything of the program has run.
entry:
    mov r15, rsp                        ; r15 = empty-stack mark
    mov edi, BLOCKS
.scan:
    movzx eax, byte [rdi + 15]
    cmp eax, TAG_BEGIN
    je .open
    cmp eax, TAG_END
    je .close
    cmp eax, TAG_BAD
    je bad_cap
    cmp eax, TAG_STOP
    je .done
.next:
    add rdi, 16
    cmp edi, CODE_END                   ; never read past the end of the code segment
    jb .scan
    jmp too_big
.open:
    push rdi
    jmp .next
.close:
    cmp rsp, r15
    je bad_close
    pop rsi                             ; the matching Benjamin
    mov rdx, rdi
    sub rdx, rsi                        ; d = distance from Benjamin to bEnjamin
    lea rax, [rdx + 7]                  ; (end + 16) - (begin + 9)
    mov [rsi + 5], eax
    neg rdx
    add rdx, 7                          ; (begin + 16) - (end + 9)
    mov [rdi + 5], edx
    jmp .next
.done:
    cmp rsp, r15
    jne bad_open
    xor r14d, r14d
    mov ebx, TAPE
    mov ebp, err
    mov r12d, out
    mov r13d, inp
    mov r15d, quit
    jmp BLOCKS

bad_cap:
    mov esi, m_cap
    mov edx, m_cap_len
    jmp fail
bad_close:
    mov esi, m_close
    mov edx, m_close_len
    jmp fail
bad_open:
    mov esi, m_open
    mov edx, m_open_len
    jmp fail
too_big:
    mov esi, m_big
    mov edx, m_big_len
    jmp fail

; fail: write rdx bytes at rsi to stderr, exit_group(1)
fail:
    mov eax, 1
    mov edi, 2
    syscall
    mov eax, 231
    mov edi, 1
    syscall

; ---------------------------------------------------------------- routines
; flush: write the output buffer to fd 1 (a short write is repeated).
flush:
    test r14d, r14d
    jz .ret
    mov esi, OUTBUF
    mov edx, r14d
.again:
    mov eax, 1
    mov edi, 1
    syscall
    cmp rax, -4                         ; EINTR
    je .again
    test rax, rax
    jle .drop                           ; other error: give up on the buffer
    add rsi, rax
    sub rdx, rax
    jnz .again
.drop:
    xor r14d, r14d
.ret:
    ret

; out: append [rbx] to the output buffer; flush when it is full.
out:
    mov al, [rbx]
    mov [r14 + OUTBUF], al
    inc r14d
    cmp r14d, OUTSZ
    jae flush
    ret

; inp: flush the output, then read one byte into [rbx]; end of input gives 0.
inp:
    call flush
.retry:
    xor eax, eax
    xor edi, edi
    mov rsi, rbx
    mov edx, 1
    syscall
    cmp rax, 1
    je .ok
    cmp rax, -4
    je .retry
    mov byte [rbx], 0
.ok:
    ret

; err: the pointer left the tape.
err:
    call flush
    mov esi, m_tape
    mov edx, m_tape_len
    jmp fail

; quit: normal end of the program.
quit:
    call flush
    xor edi, edi
    mov eax, 231
    syscall

m_cap:   db "benjamin: bad capitalization", 10
m_cap_len equ $ - m_cap
m_close: db "benjamin: bEnjamin (end loop) with no matching Benjamin", 10
m_close_len equ $ - m_close
m_open:  db "benjamin: Benjamin (begin loop) with no matching bEnjamin", 10
m_open_len equ $ - m_open
m_big:   db "benjamin: program too large", 10
m_big_len equ $ - m_big
m_tape:  db "benjamin: pointer moved off the tape", 10
m_tape_len equ $ - m_tape

    times BLOCKS_OFF - ($ - $$) db 0xcc            ; never executed

; ------------------------------------------------------------------ blocks
; Every block is 16 bytes. The last 4..7 bytes are a NOP whose displacement's
; last byte is the block's tag, so byte 15 identifies the block and the CPU
; just skips the padding. The compiler writes these templates verbatim.
%macro nop6 0
    db 0x66, 0x0f, 0x1f, 0x44, 0x00, 0x00
%endmacro
%macro nop7 0
    db 0x0f, 0x1f, 0x80, 0x00, 0x00, 0x00, 0x00
%endmacro
%macro tagnop4 1
    db 0x0f, 0x1f, 0x40, %1
%endmacro
%macro tagnop7 1
    db 0x0f, 0x1f, 0x80, 0x00, 0x00, 0x00, %1
%endmacro

blk_begin:                              ; Benjamin
    cmp byte [rbx], 0
    db 0x0f, 0x84                       ; jz near rel32, patched by the start-up code
    dd 0
    tagnop7 TAG_BEGIN
blk_end:                                ; bEnjamin
    cmp byte [rbx], 0
    db 0x0f, 0x85                       ; jnz near rel32, patched by the start-up code
    dd 0
    tagnop7 TAG_END
blk_right:                              ; beNjamin
    inc ebx
    cmp ebx, TAPE_END
    jb $ + 4
    call rbp
    tagnop4 TAG_RIGHT
blk_left:                               ; benJamin
    dec ebx
    cmp ebx, TAPE
    jae $ + 4
    call rbp
    tagnop4 TAG_LEFT
blk_inc:                                ; benjAmin
    inc byte [rbx]
    nop7
    tagnop7 TAG_INC
blk_dec:                                ; benjaMin
    dec byte [rbx]
    nop7
    tagnop7 TAG_DEC
blk_out:                                ; benjamIn
    call r12
    nop6
    tagnop7 TAG_OUT
blk_in:                                 ; benjamiN
    call r13
    nop6
    tagnop7 TAG_IN
blk_bad:                                ; a word that is not a command
    ud2
    nop7
    tagnop7 TAG_BAD
blk_stop:                               ; end of the program
    jmp r15
    nop6
    tagnop7 TAG_STOP
