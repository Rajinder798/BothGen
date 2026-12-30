# SPDX-FileCopyrightText: 2026 Rajinder Singh
# SPDX-License-Identifier: GPL-2.0-or-later
# See LICENSE in the project root for the full license text.

# Astro Bot 01.019.000: makes a step of the game as long as the last pictures took. The game calls
# this once for every picture instead of the function that returns the length of a step (0x3550).
# It takes the time from the game's own start stamp of the frame, follows it by a quarter of the
# difference, and sets the step with the game's own function (0x34C0), so all three forms agree.
#
# as -o clock.o research/ps5/astro-bot-clock.s
# ld -Ttext=0x74be000 --defsym PREV=0x74bf000 --defsym STEP_US=0x8ff0050 --defsym SIXTY=0x834c4a8 \
#    --defsym MILLION=0x834c688 --defsym SETRATE=0x34c0 --defsym STEP_S=0x8ff0048 -o clock.elf clock.o
# objcopy -O binary -j .text clock.elf clock.bin

.intel_syntax noprefix
.text
.globl _start
_start:
  # rbx: the game's main object
  mov rax, [rbx+0x1d0]          # start of this frame, microseconds
  mov rcx, rax
  xchg rcx, [rip + PREV]        # start of the last one
  cmp dword ptr [rbx+0xac], 60
  jne done
  sub rax, rcx
  mov ecx, 41667                # longest step
  cmp rax, rcx
  cmova rax, rcx
  mov ecx, 16666                # shortest step
  cmp rax, 17500
  cmovb rax, rcx
  mov rdx, [rip + STEP_US]
  sub rax, rdx
  sar rax, 2
  add rax, rdx
  vmovsd xmm0, qword ptr [rip + SIXTY]
  cmp rax, rcx
  jbe set
  vxorps xmm1, xmm1, xmm1
  vcvtsi2sd xmm1, xmm1, rax
  vmovsd xmm0, qword ptr [rip + MILLION]
  vdivsd xmm0, xmm0, xmm1
set:
  sub rsp, 8
  call SETRATE
  add rsp, 8
done:
  vmovss xmm0, dword ptr [rip + STEP_S]
  ret
