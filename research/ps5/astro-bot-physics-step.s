# SPDX-FileCopyrightText: 2026 Rajinder Singh
# SPDX-License-Identifier: GPL-2.0-or-later
# See LICENSE in the project root for the full license text.

# Astro Bot 01.019.000: a step of the physics is never longer than on a console.
#
# astro-bot-clock.s makes a step of the game up to 1/24 of a second long. The game hands the same number to its physics
# (0x10C2F35, for the function at 0xAE57B0), which a console always calls with 1/60. This limits it to 1/60 for the
# physics alone. Several short steps in a frame are not an option: the game compares its contacts with those of the last
# step and looks at them once in a frame, so hits that begin in an earlier short step would be lost.
#
# as -o physics.o research/ps5/astro-bot-physics-step.s
# ld -Ttext=0x74be180 --defsym BACK=0x10c2f3a -o physics.elf physics.o
# objcopy -O binary -j .text physics.elf physics.bin

.intel_syntax noprefix
.text
.globl _start
_start:
  vmovss xmm0, dword ptr [rbx+8]     # the length of this step, seconds
  vminss xmm0, xmm0, dword ptr [rip + limit]
  jmp BACK
limit:
  .float 0.016666668
