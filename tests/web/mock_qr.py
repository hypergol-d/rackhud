"""Small fixed Version 5-L, byte mode QR fixture encoder for the mock only."""


def multiply(a, b):
    result = 0
    while b:
        if b & 1:
            result ^= a
        a = (a << 1) ^ (0x11D if a & 128 else 0)
        b >>= 1
    return result


def matrix(text):
    data = text.encode()
    if len(data) > 106:
        raise ValueError('Mock QR codes accept up to 106 UTF-8 bytes.')
    bits = '0100' + f'{len(data):08b}' + ''.join(f'{byte:08b}' for byte in data) + '0000'
    codewords = [int(bits[i:i+8], 2) for i in range(0, len(bits), 8)]
    codewords.extend(0xEC if i % 2 == 0 else 0x11 for i in range(108 - len(codewords)))
    generator, root = [1], 1
    for _ in range(26):
        next_poly = [*generator, 0]
        for i, coeff in enumerate(generator):
            next_poly[i + 1] ^= multiply(coeff, root)
        generator = next_poly
        root = multiply(root, 2)
    remainder = codewords + [0] * 26
    for i in range(108):
        factor = remainder[i]
        for j, coeff in enumerate(generator):
            remainder[i + j] ^= multiply(coeff, factor)
    stream = iter(''.join(f'{byte:08b}' for byte in codewords + remainder[-26:]))
    n = 37
    grid = [[None] * n for _ in range(n)]

    def set_at(x, y, color):
        if 0 <= x < n and 0 <= y < n:
            grid[y][x] = int(color)

    for i in range(n):
        set_at(6, i, i % 2 == 0)
        set_at(i, 6, i % 2 == 0)
    for x, y in ((3, 3), (n - 4, 3), (3, n - 4)):
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                set_at(x + dx, y + dy, max(abs(dx), abs(dy)) not in (2, 4))
    for dy in range(-2, 3):
        for dx in range(-2, 3):
            set_at(30 + dx, 30 + dy, max(abs(dx), abs(dy)) != 1)
    for i in range(15):
        bit = (0x77C4 >> i) & 1
        if i <= 5:
            set_at(8, i, bit)
        elif i == 6:
            set_at(8, 7, bit)
        elif i == 7:
            set_at(8, 8, bit)
        elif i == 8:
            set_at(7, 8, bit)
        else:
            set_at(14 - i, 8, bit)
        if i < 8:
            set_at(n - 1 - i, 8, bit)
        else:
            set_at(8, n - 15 + i, bit)
    set_at(8, n - 8, 1)
    right, upward = n - 1, True
    while right >= 1:
        if right == 6:
            right -= 1
        for y in (range(n - 1, -1, -1) if upward else range(n)):
            for x in (right, right - 1):
                if grid[y][x] is None:
                    set_at(x, y, int(next(stream, '0')) ^ int((x + y) % 2 == 0))
        right -= 2
        upward = not upward
    return grid


def svg_qr(text):
    path = ''.join(f'M{x+4} {y+4}h1v1h-1z' for y, row in enumerate(matrix(text)) for x, bit in enumerate(row) if bit)
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 45 45" shape-rendering="crispEdges"><path fill="white" d="M0 0h45v45H0z"/><path d="{path}"/></svg>'
