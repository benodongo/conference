"""Small, fixed QR version 3-L byte encoder for opaque badge credentials."""


def _multiply(left, right):
    result = 0
    for _ in range(8):
        if right & 1:
            result ^= left
        left <<= 1
        if left & 0x100:
            left ^= 0x11D
        right >>= 1
    return result


def _codewords(payload):
    content = payload.encode("utf-8")
    if len(content) > 53:
        raise ValueError("Version 3-L badge QR payloads are limited to 53 bytes.")
    bits = "0100" + f"{len(content):08b}" + "".join(f"{byte:08b}" for byte in content)
    bits += "0" * min(4, 440 - len(bits))
    bits += "0" * (-len(bits) % 8)
    data = [int(bits[index:index + 8], 2) for index in range(0, len(bits), 8)]
    while len(data) < 55:
        data.append((0xEC, 0x11)[(len(data) - len(bits) // 8) % 2])
    polynomial = [1]
    root = 1
    for _ in range(15):
        product = [0] * (len(polynomial) + 1)
        for index, coefficient in enumerate(polynomial):
            product[index] ^= coefficient
            product[index + 1] ^= _multiply(coefficient, root)
        polynomial = product
        root = _multiply(root, 2)
    remainder = data + [0] * 15
    for index in range(55):
        factor = remainder[index]
        for offset, coefficient in enumerate(polynomial):
            remainder[index + offset] ^= _multiply(factor, coefficient)
    return data + remainder[-15:]


def matrix(payload):
    size = 29
    grid = [[None] * size for _ in range(size)]
    for left, top in [(0, 0), (22, 0), (0, 22)]:
        for dy in range(-1, 8):
            for dx in range(-1, 8):
                if 0 <= top + dy < size and 0 <= left + dx < size:
                    grid[top + dy][left + dx] = (
                        0 <= dx <= 6 and 0 <= dy <= 6
                        and (dx in (0, 6) or dy in (0, 6) or (2 <= dx <= 4 and 2 <= dy <= 4))
                    )
    for index in range(8, size - 8):
        grid[6][index] = grid[index][6] = index % 2 == 0
    for dy in range(-2, 3):
        for dx in range(-2, 3):
            grid[22 + dy][22 + dx] = max(abs(dx), abs(dy)) in (0, 2)
    vertical, horizontal = [], []
    for index in range(15):
        vertical.append((8, index if index < 6 else index + 1 if index < 8 else size - 15 + index))
        horizontal.append((size - index - 1 if index < 8 else 15 - index if index == 8 else 14 - index, 8))
    for x, y in vertical + horizontal:
        grid[y][x] = False
    grid[size - 8][8] = True
    bits = "".join(f"{byte:08b}" for byte in _codewords(payload)) + "0" * 7
    position = 0
    right, upwards = size - 1, True
    while right >= 1:
        if right == 6:
            right -= 1
        for offset in range(size):
            y = size - 1 - offset if upwards else offset
            for x in (right, right - 1):
                if grid[y][x] is None:
                    grid[y][x] = (bits[position] == "1") != ((x + y) % 2 == 0)
                    position += 1
        upwards = not upwards
        right -= 2
    if position != len(bits):
        raise ValueError("QR data placement did not fill the expected modules.")
    # L-level, mask 0: BCH-protected format information.
    for index, ((vx, vy), (hx, hy)) in enumerate(zip(vertical, horizontal)):
        grid[vy][vx] = grid[hy][hx] = bool((0x77C4 >> index) & 1)
    return grid


def svg(payload):
    grid = matrix(payload)
    path = "".join(
        f"M{x + 4},{y + 4}h1v1h-1z" for y, row in enumerate(grid) for x, dark in enumerate(row) if dark
    )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 37 37" shape-rendering="crispEdges">'
        '<rect width="37" height="37" fill="white"/>'
        f'<path d="{path}" fill="black"/></svg>'
    )
