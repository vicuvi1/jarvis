"""A QR code for the pairing address, so nobody types it on a phone.

Only what this needs: plain text up to 134 bytes, error correction level L, versions 1 to 6. A code
is a square of dark and light modules: three big corner squares to find it, dotted lines to count along,
the text in the rest, and check bytes (Reed-Solomon) that repair what the camera misreads.
"""
# Per version: (bytes of text and header together, check bytes per block, blocks)
SIZES = {1: (19, 7, 1), 2: (34, 10, 1), 3: (55, 15, 1), 4: (80, 20, 1), 5: (108, 26, 1), 6: (136, 18, 2)}
QUIET = 4  # light modules around the code, or cameras don't find it


def _multiply(a: int, b: int) -> int:
    """Multiplication of two bytes the way Reed-Solomon counts (the field GF(256))."""
    result = 0
    while b:
        if b & 1:
            result ^= a
        a = (a << 1) ^ (0x11D if a & 0x80 else 0)
        b >>= 1
    return result


def _check_bytes(data: list[int], count: int) -> list[int]:
    """The remainder of the data divided by the generator (x - 2^0)(x - 2^1)...(x - 2^(count-1))."""
    generator, root = [1], 1
    for _ in range(count):
        longer = [*generator, 0]
        for place, value in enumerate(generator):
            longer[place + 1] ^= _multiply(value, root)
        generator, root = longer, _multiply(root, 2)
    rest = data + [0] * count
    for place in range(len(data)):
        factor = rest[place]
        for step, value in enumerate(generator):
            rest[place + step] ^= _multiply(value, factor)
    return rest[len(data):]


def _codewords(text: bytes, version: int) -> list[int]:
    """Header, text and filling, then the check bytes; two blocks are dealt out in turns."""
    room, checks, blocks = SIZES[version]
    bits = "0100" + f"{len(text):08b}" + "".join(f"{byte:08b}" for byte in text) + "0000"
    bits += "0" * (-len(bits) % 8)
    data = [int(bits[at:at + 8], 2) for at in range(0, len(bits), 8)][:room]
    data += [(0xEC, 0x11)[place % 2] for place in range(room - len(data))]
    size = room // blocks
    parts = [data[at:at + size] for at in range(0, room, size)]
    dealt = [part[place] for place in range(size) for part in parts]
    repairs = [_check_bytes(part, checks) for part in parts]
    return dealt + [repair[place] for place in range(checks) for repair in repairs]


def _frame(version: int) -> list[list[bool | None]]:
    """The fixed modules; None where the text goes."""
    size = 17 + 4 * version
    grid = [[None] * size for _ in range(size)]
    for top, left in ((0, 0), (0, size - 7), (size - 7, 0)):
        for row in range(max(0, top - 1), min(size, top + 8)):
            for column in range(max(0, left - 1), min(size, left + 8)):
                ring = max(abs(row - top - 3), abs(column - left - 3))
                grid[row][column] = ring in (0, 1, 3)
    if version > 1:
        for row in range(size - 9, size - 4):
            for column in range(size - 9, size - 4):
                grid[row][column] = max(abs(row - size + 7), abs(column - size + 7)) != 1
    for place in range(8, size - 8):
        grid[6][place] = grid[place][6] = place % 2 == 0
    _write_format(grid)
    return grid


def _write_format(grid: list[list[bool | None]]):
    """Which level and mask are used (always L and mask 0), written twice with its own check bits."""
    size = len(grid)
    value = 0b01000 << 10
    for shift in range(4, -1, -1):
        if value >> (shift + 10) & 1:
            value ^= 0b10100110111 << shift
    bits = ((0b01000 << 10) | value) ^ 0b101010000010010
    first = [(8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8), (7, 8),
             (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8)]
    second = [(size - 1 - place, 8) for place in range(7)] + [(8, size - 8 + place) for place in range(8)]
    for place in range(15):
        dark = bool(bits >> (14 - place) & 1)
        for row, column in (first[place], second[place]):
            grid[row][column] = dark
    grid[size - 8][8] = True


def matrix(text: str) -> list[list[bool]]:
    """Rows of modules, True for dark, without the light edge. ValueError when the text is too long."""
    data = text.encode()
    version = next((v for v, (room, _, _) in SIZES.items() if len(data) + 2 <= room), None)
    if not version:
        raise ValueError("Too long for this QR code")
    grid = _frame(version)
    size = len(grid)
    bits = iter("".join(f"{byte:08b}" for byte in _codewords(data, version)))
    upwards = True
    for right in (column for column in range(size - 1, 0, -2)):
        right -= right <= 6  # the dotted column is skipped
        for row in range(size - 1, -1, -1) if upwards else range(size):
            for column in (right, right - 1):
                if grid[row][column] is None:
                    grid[row][column] = (next(bits, "0") == "1") != ((row + column) % 2 == 0)
        upwards = not upwards
    return grid


def svg_path(text: str) -> dict:
    """{size, path} for an SVG: one little square per dark module, the light edge included in the size."""
    rows = matrix(text)
    path = "".join(f"M{column + QUIET} {row + QUIET}h1v1h-1z"
                   for row, line in enumerate(rows) for column, dark in enumerate(line) if dark)
    return {"size": len(rows) + 2 * QUIET, "path": path}
