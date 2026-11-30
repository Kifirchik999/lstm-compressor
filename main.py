"""Общий скрипт: обучение при кодировании, декодирование и сравнение."""
import argparse
import contextlib
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import sys
import time
import traceback

os.environ['CUDA_VISIBLE_DEVICES'] = '-1'
import torch
import codec
from model import configure_cpu

ROOT = Path(__file__).resolve().parent
ENWIK5_SHA256 = '581bee9758c531de3795885a1adb331b9c51bfdeefd9a63407815479e22a9072'


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def require_distinct(source, target):
    if Path(source).resolve() == Path(target).resolve():
        raise ValueError('Input and output must be different files')
    Path(target).parent.mkdir(parents=True, exist_ok=True)


def measure(input_file, folder, name, memory, auxiliary=True):
    archive = folder / (name + '.nac')
    restored = folder / (name + '.restored')
    config = dict(codec.DEFAULT, memory=memory, auxiliary=auxiliary)
    print(f'\n{name}: compress', flush=True)
    start = time.perf_counter()
    info = codec.compress(input_file, archive, config, progress=True)
    encode_time = time.perf_counter() - start
    print(f'{name}: decompress', flush=True)
    start = time.perf_counter()
    codec.decompress(archive, restored, progress=True)
    decode_time = time.perf_counter() - start
    equal = input_file.read_bytes() == restored.read_bytes()
    if not equal:
        raise RuntimeError(name + ': byte mismatch')
    result = dict(name=name, original_bytes=input_file.stat().st_size,
                  compressed_bytes=archive.stat().st_size, **info,
                  encode_seconds=encode_time, decode_seconds=decode_time,
                  total_seconds=encode_time + decode_time,
                  compression_ratio=input_file.stat().st_size / archive.stat().st_size,
                  byte_equal=equal, sha256=sha256(restored), config=config)
    print(json.dumps(result, ensure_ascii=False), flush=True)
    return result


def measure_baseline(input_file, folder):
    # Сам исходный файл преподавателя не редактируется.
    spec = importlib.util.spec_from_file_location('teacher_baseline', ROOT / 'vendor' / 'baseline.py')
    module = importlib.util.module_from_spec(spec)
    # Исходный код ищет params.json в cwd. Изолируем его от случайных настроек.
    import tempfile
    old_cwd = Path.cwd()
    with tempfile.TemporaryDirectory() as temp:
        try:
            os.chdir(temp)
            spec.loader.exec_module(module)
        finally:
            os.chdir(old_cwd)
    configure_cpu(1234)
    module.path_to_file = str(input_file)
    module.path_to_compressed = str(folder / 'baseline.dat')
    module.path_to_decompressed = str(folder / 'baseline.restored')
    print('\nbaseline: compress', flush=True)
    start = time.perf_counter()
    module.compression()
    encode_time = time.perf_counter() - start
    print('baseline: decompress', flush=True)
    start = time.perf_counter()
    module.decompression()
    decode_time = time.perf_counter() - start
    archive, restored = Path(module.path_to_compressed), Path(module.path_to_decompressed)
    equal = input_file.read_bytes() == restored.read_bytes()
    if not equal:
        raise RuntimeError('Baseline: byte mismatch')
    result = dict(name='baseline', original_bytes=input_file.stat().st_size,
                  compressed_bytes=archive.stat().st_size,
                  encode_seconds=encode_time, decode_seconds=decode_time,
                  total_seconds=encode_time + decode_time,
                  compression_ratio=input_file.stat().st_size / archive.stat().st_size,
                  byte_equal=equal, sha256=sha256(restored), config=module.DEFAULT_PARAMS)
    print(json.dumps(result), flush=True)
    return result


class Tee:
    def __init__(self, *streams):
        self.streams = streams

    def write(self, value):
        for stream in self.streams:
            stream.write(value)
        self.flush()
        return len(value)

    def flush(self):
        for stream in self.streams:
            stream.flush()


def benchmark(args):
    input_file = Path(args.input).resolve()
    input_digest = sha256(input_file)
    if input_file == (ROOT / 'data' / 'enwik5').resolve():
        if input_file.stat().st_size != 100000 or input_digest != ENWIK5_SHA256:
            raise ValueError('Bundled enwik5 is not the original 100000 bytes; restore it from the repository.')
    folder = Path(args.out).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / 'benchmark.log').open('w', encoding='utf-8') as log:
        with contextlib.redirect_stdout(Tee(sys.stdout, log)):
            info = dict(python=sys.version, torch=torch.__version__,
                        platform=platform.platform(), processor=platform.processor(),
                        logical_cpus=os.cpu_count(), torch_threads=1,
                        input_sha256=input_digest, input_bytes=input_file.stat().st_size,
                        source_commit='7596c6375bdfbef8e9131c725962cbffb5f5796a',
                        measurements=[])
            print(json.dumps({k: v for k, v in info.items() if k != 'measurements'}, indent=2))
            for function in [lambda: measure_baseline(input_file, folder),
                             lambda: measure(input_file, folder, 'improved', True)]:
                info['measurements'].append(function())
                save_json(folder / 'benchmark.json', info)
            if not args.skip_ablation:
                info['measurements'].append(measure(input_file, folder, 'without_memory', False))
                info['measurements'].append(measure(input_file, folder, 'without_auxiliary', True, False))
            baseline, improved = info['measurements'][:2]
            gain = baseline['compressed_bytes'] / improved['compressed_bytes'] - 1
            encode_growth = improved['encode_seconds'] / baseline['encode_seconds'] - 1
            decode_growth = improved['decode_seconds'] / baseline['decode_seconds'] - 1
            total_growth = improved['total_seconds'] / baseline['total_seconds'] - 1
            info['criteria'] = dict(compression_ratio_gain=gain, encode_time_growth=encode_growth,
                                    decode_time_growth=decode_growth, total_time_growth=total_growth,
                                    compression_pass=gain >= 0.10,
                                    time_pass=max(encode_growth, decode_growth, total_growth) <= 0.50,
                                    lossless_pass=all(r['byte_equal'] for r in info['measurements']))
            info['criteria']['all_pass'] = all(info['criteria'][key] for key in
                                               ('compression_pass', 'time_pass', 'lossless_pass'))
            save_json(folder / 'benchmark.json', info)
            print('\nCRITERIA: ' + json.dumps(info['criteria'], ensure_ascii=False), flush=True)
            if not info['criteria']['all_pass']:
                raise RuntimeError('One or more laboratory criteria were not met; see benchmark.json')


def verify_independent_decode(folder, original_file):
    import shutil
    import subprocess
    import tempfile
    folder = Path(folder).resolve()
    original = Path(original_file).read_bytes()
    with tempfile.TemporaryDirectory() as temp:
        isolated = Path(temp)
        for name in ('main.py', 'model.py', 'codec.py', 'ArithmeticCoder.py'):
            shutil.copy2(ROOT / name, isolated / name)
        completed = subprocess.run(
            [sys.executable, str(isolated / 'main.py'), 'decompress',
             str(folder / 'improved.nac'), str(isolated / 'restored.bin')],
            cwd=isolated, check=True, capture_output=True, text=True, timeout=1800)
        restored = (isolated / 'restored.bin').read_bytes()
        if restored != original:
            raise RuntimeError('Independent decoder: byte mismatch')
        result = dict(byte_equal=True, new_process=True,
                      original_present_in_decoder_directory=False,
                      sha256=hashlib.sha256(restored).hexdigest(), stdout=completed.stdout)
        save_json(folder / 'independent_decode.json', result)
        print('INDEPENDENT DECODE PASSED', flush=True)


def main():
    parser = argparse.ArgumentParser(description='Учебный байтовый нейросетевой архиватор, Python 3.10')
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('compress', 'decompress'):
        command = sub.add_parser(name)
        command.add_argument('input')
        command.add_argument('output')
    for name in ('benchmark', 'verify'):
        command = sub.add_parser(name)
        command.add_argument('--input', default=str(ROOT / 'data' / 'enwik5'))
        command.add_argument('--out', default=str(ROOT / 'results' / 'local'))
        command.add_argument('--skip-ablation', action='store_true')
    sub.add_parser('selftest')
    args = parser.parse_args()
    if args.command in ('benchmark', 'verify'):
        benchmark(args)
        if args.command == 'verify':
            verify_independent_decode(args.out, args.input)
    elif args.command == 'selftest':
        import selftest
        selftest.run()
    else:
        require_distinct(args.input, args.output)
        start = time.perf_counter()
        if args.command == 'compress':
            result = codec.compress(args.input, args.output, progress=True)
        else:
            result = codec.decompress(args.input, args.output, progress=True)
        result['seconds'] = time.perf_counter() - start
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
