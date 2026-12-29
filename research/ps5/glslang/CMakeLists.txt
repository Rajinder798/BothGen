# SPDX-FileCopyrightText: 2026 Rajinder Singh
# SPDX-License-Identifier: GPL-2.0-or-later
# See LICENSE in the project root for the full license text.

# Host-only glslangValidator with the SPIR-V optimizer, which KytyPS5's build needs for -Os.
# Uses the SPIRV-Tools that KytyPS5 pins. Called by tools/build_ps5_engine.py.
cmake_minimum_required(VERSION 3.22.1)
project(ps5_glslang LANGUAGES C CXX)

set(SPIRV_SKIP_TESTS ON CACHE BOOL "" FORCE)
set(SPIRV_SKIP_EXECUTABLES ON CACHE BOOL "" FORCE)
set(SPIRV_WERROR OFF CACHE BOOL "" FORCE)
set(GLSLANG_TESTS OFF CACHE BOOL "" FORCE)
set(GLSLANG_ENABLE_INSTALL OFF CACHE BOOL "" FORCE)
set(ENABLE_GLSLANG_BINARIES ON CACHE BOOL "" FORCE)
set(ENABLE_OPT ON CACHE BOOL "" FORCE)

add_subdirectory("${KYTY_THIRD_PARTY}/SPIRV-Headers" spirv-headers)
set(SPIRV-Headers_SOURCE_DIR "${KYTY_THIRD_PARTY}/SPIRV-Headers")
add_subdirectory("${KYTY_THIRD_PARTY}/SPIRV-Tools" spirv-tools)
add_subdirectory("${GLSLANG_SOURCE}" glslang)
