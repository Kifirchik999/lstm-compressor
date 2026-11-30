"""Проверка побайтового восстановления и отказа на повреждённом контейнере."""
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import codec


def run():
    rng = random.Random(2026)
    cases = {
        'empty': b'',
        'single': b'\xff',
        'one_symbol': b'Z' * 257,
        'all_bytes': bytes(range(256)),
        'binary': bytes(rng.randrange(256) for _ in range(513)),
        'utf8': ('Привет, мир! Казахский: Ә Ғ Қ Ң Ө Ұ Ү Һ І.\n' * 7).encode(),
        'periodic': b'ABACABAD\x00\xff' * 100,
        'short_tail': b'hello world' * 23,
    }
    results = []
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        for name, raw in cases.items():
            source, archive, restored = folder / 'input', folder / 'archive', folder / 'restored'
            source.write_bytes(raw)
            # Маленькая сеть ускоряет тест; проверяется тот же формат и тот же цикл.
            config = dict(codec.DEFAULT, hidden=24, embedding=8, batch=8)
            codec.compress(source, archive, config)
            codec.decompress(archive, restored)
            assert restored.read_bytes() == raw, name
            first = archive.read_bytes()
            codec.compress(source, archive, config)
            assert archive.read_bytes() == first, name + ': nondeterministic encoding'
            results.append(dict(case=name, input_bytes=len(raw), byte_equal=True, deterministic=True))
            print('PASS ' + name, flush=True)
        # Декодер в новом процессе получает только архив и целевой путь.
        subprocess.run([sys.executable, str(Path(__file__).with_name('main.py')),
                        'decompress', str(archive), str(restored)], check=True, capture_output=True)
        assert restored.read_bytes() == cases['short_tail']
        for name, content in [('truncated', first[:-1]), ('bad_magic', b'FAIL' + first[4:]),
                              ('corrupt_payload', first[:-1] + bytes([first[-1] ^ 1]))]:
            archive.write_bytes(content)
            try:
                codec.decompress(archive, restored)
            except (ValueError, EOFError):
                results.append(dict(case=name, rejected=True))
                print('PASS reject ' + name, flush=True)
            else:
                raise AssertionError('Accepted invalid archive: ' + name)
    result = dict(success=True, fresh_process_decoder=True, tests=results)
    destination = Path(__file__).parent / 'results' / 'selftest.json'
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(result, indent=2), encoding='utf-8')
    print('SELFTEST PASSED', flush=True)
