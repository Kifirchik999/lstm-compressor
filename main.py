"""Запуск лабораторной: сжать, восстановить, проверить; сравнить с baseline."""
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


def check_input(path):
    path = Path(path).resolve()
    digest = sha256(path)
    if path == (ROOT / 'enwik5').resolve():
        if path.stat().st_size != 100000 or digest != ENWIK5_SHA256:
            raise ValueError('enwik5 must contain the original 100000 bytes; extract a clean copy.')
    return path


def measure(input_file, folder, name, memory, auxiliary=True, stages=False):
    archive = folder / (name + '.nac')
    restored = folder / (name + '.restored')
    config = dict(codec.DEFAULT, memory=memory, auxiliary=auxiliary)
    print('1/3 COMPRESS: enwik5 -> result/improved.nac' if stages else f'\n{name}: compress', flush=True)
    start = time.perf_counter()
    info = codec.compress(input_file, archive, config, progress=True)
    encode_time = time.perf_counter() - start
    print('2/3 DECOMPRESS: result/improved.nac -> result/improved.restored' if stages else f'{name}: decompress', flush=True)
    start = time.perf_counter()
    codec.decompress(archive, restored, progress=True)
    decode_time = time.perf_counter() - start
    equal = input_file.read_bytes() == restored.read_bytes()
    if not equal:
        raise RuntimeError(name + ': byte mismatch')
    if stages:
        print('3/3 CHECK: restored bytes are identical to enwik5', flush=True)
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
    spec = importlib.util.spec_from_file_location('teacher_baseline', ROOT / 'baseline.py')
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
    input_file = check_input(args.input)
    input_digest = sha256(input_file)
    folder = Path(args.out).resolve()
    if folder == input_file or folder in input_file.parents:
        raise ValueError('Use a separate output directory, for example result.')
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
            summary = summary_text(info['measurements'])
            summary += f'Compression-ratio gain: {gain * 100:.3f}% (required >= 10%)\n'
            summary += f'Total-time change: {total_growth * 100:+.2f}% (allowed <= +50%)\n'
            summary += 'Requirements: ' + ('PASS' if info['criteria']['all_pass'] else 'FAIL') + '\n'
            (folder / 'result.txt').write_text(summary, encoding='utf-8')
            print('\n' + summary, flush=True)
            print('\nCRITERIA: ' + json.dumps(info['criteria'], ensure_ascii=False), flush=True)
            if not info['criteria']['all_pass']:
                raise RuntimeError('One or more laboratory criteria were not met; see benchmark.json')


def summary_text(rows):
    text = 'Model | Input bytes | Archive bytes | Ratio | Encode s | Decode s | Total s\n'
    for r in rows:
        text += (f"{r['name']} | {r['original_bytes']} | {r['compressed_bytes']} | "
                 f"{r['compression_ratio']:.4f} | {r['encode_seconds']:.2f} | "
                 f"{r['decode_seconds']:.2f} | {r['total_seconds']:.2f}\n")
    return text


def demo():
    source = check_input(ROOT / 'enwik5')
    folder = ROOT / 'result'
    folder.mkdir(exist_ok=True)
    with (folder / 'run.log').open('w', encoding='utf-8') as log:
        with contextlib.redirect_stdout(Tee(sys.stdout, log)):
            row = measure(source, folder, 'improved', True, stages=True)
            summary = summary_text([row])
            summary += 'Byte-for-byte comparison: PASS\nSHA-256: ' + row['sha256'] + '\n'
            summary += 'Archive: result/improved.nac\nRestored file: result/improved.restored\n'
            (folder / 'result.txt').write_text(summary, encoding='utf-8')
            save_json(folder / 'run.json', row)
            print('\n' + summary, flush=True)


def main():
    parser = argparse.ArgumentParser(description='Учебный байтовый нейросетевой архиватор, Python 3.10')
    sub = parser.add_subparsers(dest='command')
    for name in ('compress', 'decompress'):
        command = sub.add_parser(name)
        command.add_argument('input')
        command.add_argument('output')
    command = sub.add_parser('compare', help='Compare baseline and modified model on the same CPU')
    command.add_argument('--input', default=str(ROOT / 'enwik5'))
    command.add_argument('--out', default=str(ROOT / 'result'))
    args = parser.parse_args()
    if args.command is None:
        demo()
    elif args.command == 'compare':
        benchmark(args)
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
