# SPDX-FileCopyrightText: 2026 Rajinder Singh
# SPDX-License-Identifier: GPL-2.0-or-later
# See LICENSE in the project root for the full license text.

"""Compare made frames with the true ones: a moving picture with a still sign on top of it."""
from pathlib import Path
import random
import subprocess
import sys
import tempfile

WIDTH, HEIGHT, MOTION = 192, 128, 6
SIGN = (range(20, 60), range(16, 40))


def scenery(seed):
    """Smooth random hills, wider than the screen."""
    dice = random.Random(seed)
    size, rows, columns = 12, HEIGHT // 12 + 3, (WIDTH + 40) // 12 + 3
    grid = [[[dice.randrange(256) for _ in range(3)] for _ in range(columns)] for _ in range(rows)]

    def at(x, y):
        column, row, fx, fy = x // size, y // size, x % size / size, y % size / size
        return [round((grid[row][column][i] * (1 - fx) + grid[row][column + 1][i] * fx) * (1 - fy)
                      + (grid[row + 1][column][i] * (1 - fx) + grid[row + 1][column + 1][i] * fx) * fy) for i in range(3)]
    return at


def picture(at, shift):
    data = bytearray()
    for y in range(HEIGHT):
        for x in range(WIDTH):
            if x in SIGN[0] and y in SIGN[1]:
                data += bytes((255, 255, 0, 255) if (x // 4 + y // 4) % 2 else (0, 0, 80, 255))
            else:
                data += bytes((*at(x + shift, y), 255))
    return bytes(data)


def difference(first, second, columns=range(WIDTH), rows=range(HEIGHT)):
    total = sum(abs(first[(y * WIDTH + x) * 4 + i] - second[(y * WIDTH + x) * 4 + i])
                for y in rows for x in columns for i in range(3))
    return total / (len(columns) * len(rows) * 3)


def main(program):
    first, other = scenery(1), scenery(2)
    before, true, after = (picture(first, shift) for shift in (0, MOTION, 2 * MOTION))
    with tempfile.TemporaryDirectory() as folder:
        paths = []
        for index, data in enumerate((before, after, after, picture(other, 0))):
            paths.append(Path(folder, f"{index}.raw"))
            paths[-1].write_bytes(data)
        result = subprocess.run([program, str(WIDTH), str(HEIGHT), str(Path(folder, "out")), *map(str, paths)],
                                capture_output=True, text=True, timeout=50)
        if result.returncode == 77:
            return 77
        assert result.returncode == 0, result.stderr
        made = Path(folder, "out").read_bytes()
    size = WIDTH * HEIGHT * 4
    moving, still = made[:size], made[size:2 * size]
    blend = bytes((a + b) // 2 for a, b in zip(before, after))
    print(f"made {difference(moving, true):.2f} (sign {difference(moving, true, *SIGN):.2f}), blended {difference(blend, true):.2f} from the true frame")
    assert difference(moving, true) < difference(blend, true) / 4, "the motion was not followed"
    assert difference(moving, true, *SIGN) < 4, "the still sign was damaged"  # Only its edge may differ
    assert still == after, "a picture that stands still must stay exactly the same"
    scenes = [line.split("new scene ")[1][0] for line in result.stdout.splitlines()]
    assert scenes == ["0", "0", "1"], f"new scenes: {scenes}"
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
