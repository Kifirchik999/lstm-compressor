"""Формат KHM1: 52 байта заголовка для фиксированного профиля модели."""
import hashlib
import io
import struct
import zlib
from pathlib import Path
import torch
from model import process
from ArithmeticCoder import ArithmeticEncoder, ArithmeticDecoder, BitInputStream, BitOutputStream

# Профиль 0 является частью спецификации KHM1 и одинаков для всех входных файлов.
DEFAULT = dict(hidden=256, embedding=48, sequence=16, batch=64, seed=1234, memory=True, auxiliary=True)
MAGIC = b'KHM1'
HEADER = struct.Struct('>4sBIII3B32s')
CUSTOM = struct.Struct('>HHHHI')
MAX_BYTES = 64 * 1024 * 1024


def torch_version():
    return tuple(int(value) for value in torch.__version__.split('+')[0].split('.')[:3])


def compress(source, target, config=None, progress=False):
    config = dict(DEFAULT if config is None else config)
    raw = Path(source).read_bytes()
    if len(raw) > MAX_BYTES:
        raise ValueError('Maximum supported input size is 64 MiB')
    vocab = sorted(set(raw))
    lookup = {value: index for index, value in enumerate(vocab)}
    data = [lookup[value] for value in raw]
    buffer = io.BytesIO()
    bits = BitOutputStream(buffer)
    process(data, len(vocab), ArithmeticEncoder(32, bits), True, config, progress)
    while bits.numbitsfilled:
        bits.write(0)
    payload = buffer.getvalue()
    alphabet = bytearray(32)
    for value in vocab:
        alphabet[value // 8] |= 1 << (value % 8)
    keys = ('hidden', 'embedding', 'sequence', 'batch', 'seed')
    custom = any(config[key] != DEFAULT[key] for key in keys)
    flags = int(config['memory']) | (2 if custom else 0) | (4 if config['auxiliary'] else 0)
    header = HEADER.pack(MAGIC, flags, len(raw), zlib.crc32(raw), zlib.crc32(payload),
                         *torch_version(), bytes(alphabet))
    if custom:
        header += CUSTOM.pack(*(config[key] for key in keys))
    Path(target).write_bytes(header + payload)
    return dict(header_bytes=len(header), payload_bytes=len(payload), alphabet=len(vocab))


def decompress(source, target, progress=False):
    file = Path(source).read_bytes()
    if len(file) < HEADER.size:
        raise ValueError('Truncated header')
    (magic, flags, length, raw_crc, payload_crc, major, minor, patch,
     alphabet) = HEADER.unpack_from(file)
    if magic != MAGIC or flags & ~7:
        raise ValueError('Unknown archive format')
    if length > MAX_BYTES:
        raise ValueError('Archive exceeds size limit')
    if (major, minor, patch) != torch_version():
        raise ValueError(f'PyTorch version mismatch: archive={major}.{minor}.{patch}, installed={torch.__version__}')
    config = dict(DEFAULT, memory=bool(flags & 1), auxiliary=bool(flags & 4))
    offset = HEADER.size
    if flags & 2:
        if len(file) < offset + CUSTOM.size:
            raise ValueError('Truncated model configuration')
        config.update(zip(('hidden', 'embedding', 'sequence', 'batch', 'seed'),
                          CUSTOM.unpack_from(file, offset)))
        offset += CUSTOM.size
    if not (4 <= config['hidden'] <= 1024 and 1 <= config['embedding'] <= 512 and
            1 <= config['sequence'] <= 64 and 1 <= config['batch'] <= 512):
        raise ValueError('Invalid model configuration')
    vocab = [value for value in range(256) if alphabet[value // 8] & (1 << (value % 8))]
    if length and not vocab:
        raise ValueError('Empty alphabet')
    payload = file[offset:]
    if not payload or zlib.crc32(payload) != payload_crc:
        raise ValueError('Payload checksum mismatch')
    data = [0] * length
    decoder = ArithmeticDecoder(32, BitInputStream(io.BytesIO(payload)))
    process(data, len(vocab), decoder, False, config, progress)
    raw = bytes(vocab[index] for index in data)
    if zlib.crc32(raw) != raw_crc:
        raise ValueError('Decoded checksum mismatch; use the same CPU environment')
    Path(target).write_bytes(raw)
    return dict(original_bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())
