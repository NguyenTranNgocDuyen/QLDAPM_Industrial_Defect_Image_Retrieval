"""Run the local, interactive Model 3 demo without Model 1 or Model 2."""

import argparse
from base64 import b64encode
import json
import os
from pathlib import Path
from random import SystemRandom
from string import ascii_uppercase
import sys
from tempfile import TemporaryDirectory
from threading import Timer
from urllib.parse import urlsplit
import webbrowser

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

sys.path.insert(0, str(ROOT / 'image-processing'))
sys.path.insert(0, str(ROOT / 'scripts' / 'keyboard'))

from keyboard_vision.keyboard_api import KeyboardWorker, Server, handler
from keyboard_vision.positions import FULL_PROFILE, FUNCTION_PROFILE, EasyOCRKeycapReader, OCR_MIN_CONFIDENCE, PROFILE
from make_model3_fixtures import render_sample


SAMPLES = {
    'normal': (3, 'normal'),
    'swapped': (7, 'wrong'),
    'blurred': (12, 'insufficient'),
}
FOUR_ROW_SWAPS = {'2': '3', '3': '2', '[': ']', ']': '[', 'Tab': 'Enter', 'Enter': 'Tab'}
FUNCTION_ROW_SWAPS = {'F2': 'F4', 'F4': 'F2', 'F9': 'F12', 'F12': 'F9'}
RANDOM = SystemRandom()


def render_random_sample(pairs):
    letters = RANDOM.sample(ascii_uppercase, 2 * pairs)
    swaps = {}
    for first, second in zip(letters[::2], letters[1::2]):
        swaps[first] = second
        swaps[second] = first

    with TemporaryDirectory(prefix='qldapm-model3-random-') as directory:
        workspace = Path(directory)
        (workspace / 'images').mkdir()
        sample = render_sample(1, 3, 'wrong', workspace, swaps=swaps)
        image = b64encode((workspace / sample['image']).read_bytes()).decode('ascii')
    return {'imageBase64': image, 'answer': swaps}


def demo_handler(worker, files):
    workers_by_scope = {
        scope: KeyboardWorker(output_dir=worker.output_dir, profile=profile, reader=worker.reader,
                              model3_only=True, minimum=worker.minimum)
        for scope, profile in (('53', FULL_PROFILE), ('66', FUNCTION_PROFILE))
    }
    worker_handler = handler(worker)

    class DemoHandler(worker_handler):
        def analysis_worker(self):
            return workers_by_scope.get(self.headers.get('X-Keyboard-Scope'), worker)

        def do_GET(self):
            asset = files.get(urlsplit(self.path).path)
            if asset is None:
                return super().do_GET()
            path, content_type = asset
            content = path.read_bytes()
            self.send_response(200)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(content)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(content)

        def do_POST(self):
            if urlsplit(self.path).path != '/demo/random':
                return super().do_POST()
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 128:
                    raise ValueError
                data = json.loads(self.rfile.read(length))
                pairs = data.get('pairs') if isinstance(data, dict) else None
                if type(pairs) is not int or not 1 <= pairs <= 13:
                    raise ValueError
            except ValueError:
                return self.json(422, {'error': 'Chọn số cặp phím từ 1 đến 13.'})
            return self.json(200, render_random_sample(pairs))

    return DemoHandler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8013)
    parser.add_argument('--no-open', action='store_true', help='Print the URL without opening a browser.')
    parser.add_argument('--download-ocr', action='store_true', help='Allow first-run English OCR weight download.')
    parser.add_argument('--reader-weights', type=Path, help='Use a trained keycap classifier instead of EasyOCR.')
    parser.add_argument('--ocr-threshold', type=float, default=OCR_MIN_CONFIDENCE,
                        help='Minimum confidence for each OCR pass.')
    args = parser.parse_args()
    if not 0 <= args.ocr_threshold <= 1:
        parser.error('--ocr-threshold must be between 0 and 1')

    with TemporaryDirectory(prefix='qldapm-model3-demo-') as directory:
        workspace = Path(directory)
        (workspace / 'images').mkdir()
        files = {
            '/': (HERE / 'index.html', 'text/html; charset=utf-8'),
            '/demo.css': (HERE / 'demo.css', 'text/css; charset=utf-8'),
            '/demo.js': (HERE / 'demo.js', 'text/javascript; charset=utf-8'),
        }
        for name, (index, condition) in SAMPLES.items():
            sample = render_sample(1, index, condition, workspace)
            files[f'/demo/samples/{name}.png'] = (workspace / sample['image'], 'image/png')

        four_dir = workspace / 'four-rows'
        (four_dir / 'images').mkdir(parents=True)
        four_rows = render_sample(1, 3, 'wrong', four_dir, swaps=FOUR_ROW_SWAPS)
        files['/demo/samples/four-rows.png'] = (four_dir / four_rows['image'], 'image/png')
        function_dir = workspace / 'function-row'
        (function_dir / 'images').mkdir(parents=True)
        function = render_sample(1, 3, 'wrong', function_dir, swaps=FUNCTION_ROW_SWAPS, function_row=True)
        files['/demo/samples/function-row.png'] = (function_dir / function['image'], 'image/png')

        if args.reader_weights:
            from keyboard_vision.keycap_classifier import TrainedKeycapReader

            reader = TrainedKeycapReader(args.reader_weights)
        else:
            print('Dang chuan bi EasyOCR. Lan dau co the can tai trong so.', flush=True)
            reader = EasyOCRKeycapReader(os.environ.get('KEYBOARD_OCR_MODEL_DIR') or None, download=args.download_ocr)
        worker = KeyboardWorker(output_dir=workspace / 'inspections', profile=PROFILE, reader=reader,
                                model3_only=True, minimum=args.ocr_threshold)
        with Server(('127.0.0.1', args.port), demo_handler(worker, files)) as server:
            url = f'http://127.0.0.1:{server.server_port}/'
            print(f'Model 3 demo: {url}\nNhan Ctrl+C de dung.', flush=True)
            if not args.no_open:
                launcher = Timer(0.2, webbrowser.open, args=(url,))
                launcher.daemon = True
                launcher.start()
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__ == '__main__':
    main()
