# SPDX-FileCopyrightText: 2026 Rajinder Singh
# SPDX-License-Identifier: GPL-2.0-or-later
# See LICENSE in the project root for the full license text.

# Astro Bot 01.019.000: keeps a small loose object whose place is no longer a number from stopping the game.
#
# The function at 0x86C910 moves one object of the game's physics for one contact. When the object went farther than the
# reach of the triangles remembered for it, 0x86D94B jumps to code that collects new ones. The second pass over an object's
# contacts (0x86E32B) remembers none and passes a null pointer; it sets the reach to the largest number, so the jump is never taken.
# But a distance that is not a number counts as farther, and then the game reads from the null pointer and stops.
#
# The jump comes here instead. An object without a finite place goes back to where it was before this step (a coordinate
# that was already infinite becomes 0), stands still and reports no hit. All others go on as before.
#
# as -o lost.o research/ps5/astro-bot-lost-object.s
# ld -Ttext=0x74be100 --defsym KEEP=0x86d951 --defsym COLLECT=0x86da8b --defsym LARGEST=0x834b3fc -o lost.elf lost.o
# objcopy -O binary -j .text lost.elf lost.bin

.intel_syntax noprefix
.text
.globl _start
_start:
  # rbx: the solver's object, r15: its remembered triangles or null, xmm7: the square of the distance
  vucomiss xmm7, dword ptr [rip + LARGEST]
  jp lost
  ja lost
  test r15, r15
  je KEEP
  jmp COLLECT
lost:
  vmovups xmm0, [rbx+0x530]     # where it was before this step
  vsubps xmm1, xmm0, xmm0       # 0, or not a number for an infinite coordinate
  vcmpordps xmm1, xmm1, xmm1
  vandps xmm0, xmm0, xmm1
  vxorps xmm1, xmm1, xmm1
  vmovups [rbp-0x310], xmm0     # its place
  vmovups [rbp-0x300], xmm1     # its speed
  mov byte ptr [rbx+0x5ca], 0   # no new spin
  mov dword ptr [rbx+0x648], 0  # no hits to report
  jmp KEEP
