import json
from pathlib import Path
from dataclasses import replace
from string import ascii_letters, ascii_uppercase
from threading import Lock, Thread
from types import SimpleNamespace
from urllib.request import Request, urlopen

import cv2
import numpy as np
import pytest

from keyboard_vision.ansi_layout import LETTER_SLOTS, SLOTS, match_ansi_layout
from keyboard_vision import positions
from keyboard_vision.keyboard_api import CONTOUR_RETRY_MAX_SIDE, KeyboardWorker, Server, handler
from keyboard_vision.legend_case import glyph_views, i_l_shape
from keyboard_vision.pipeline import ContourFrameLocalizer, ContourKeyDetector, KeyCandidate, RectifiedKeyboard
from keyboard_vision.positions import EasyOCRKeycapReader, Reading, _legend_crop, inspect_positions, project_box

pytest.importorskip('scipy')


def board(excluded=(), *, left=19, narrow_right=False):
    image = np.full((240, 790, 3), 119, np.uint8)
    keys = {}
    for slot in SLOTS:
        reduction = 0.5 if narrow_right and slot.edge == 1 else 0.0
        center_x = left + (slot.center_x - reduction / 2) * 48
        center_y = 35 + slot.row * 49
        width, height = int((slot.width - reduction) * 48 - 6), 39
        if slot.label not in excluded:
            key = KeyCandidate(round(center_x - width / 2), round(center_y - height / 2),
                               width, height, 0, 0.97)
            keys[slot.label] = key
            cv2.rectangle(image, (key.x, key.y), (key.x + key.w - 1, key.y + key.h - 1), (25,) * 3, -1)
            cv2.putText(image, slot.label[0], (key.x + 8, key.y + 23),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.60, (245,) * 3, 2)
    return image, keys


class ScriptedReader:
    def __init__(self, legends, *, alternate=None):
        self.first = legends
        self.second = alternate if alternate is not None else legends
        self.calls = 0

    def read(self, crops):
        legends = self.first if self.calls == 0 else self.second
        self.calls += 1
        assert len(legends) == len(crops)
        return [None if letter is None else Reading(letter, .96) for letter in legends]


def letters(keys, swaps=None):
    replacements = swaps or {}
    return [replacements.get(slot.label, slot.label) for slot in LETTER_SLOTS if slot.label in keys]


@pytest.mark.parametrize('missing', ['Q', 'G'])
def test_missing_and_duplicate_do_not_shift_letters(missing):
    image, keys = board((missing,))
    duplicate = keys['E']
    noise = KeyCandidate(770, 111, 16, 16, 0, 0.43)
    frame = inspect_positions(image, np.eye(3), image.shape, [*keys.values(), duplicate, noise],
                              ScriptedReader(letters(keys)))
    assert frame.matched
    assert frame.status == 'partial'
    assert frame.checked_count == 25
    assert frame.defects() == []


def test_matches_narrow_right_edge_without_changing_letter_positions():
    _, keys = board(narrow_right=True)
    matched = match_ansi_layout(list(keys.values()))
    assert matched == {slot: keys[slot.label] for slot in LETTER_SLOTS}


@pytest.mark.parametrize('narrow_right', [False, True])
def test_ambiguous_duplicate_boards_and_cropped_anchors_are_rejected(narrow_right):
    _, original = board()
    _, second = board(left=820, narrow_right=narrow_right)
    assert match_ansi_layout([*original.values(), *second.values()]) is None
    _, cropped = board(('Tab', 'Caps Lock', 'Left Shift', 'Q', 'A', 'Z'))
    assert match_ansi_layout(list(cropped.values())) is None


@pytest.mark.parametrize(('background', 'ink'), [(150, 245), (90, 20)])
def test_legend_polarity_is_based_on_relative_contrast(background, ink):
    crop = np.full((46, 48), background, np.uint8)
    cv2.putText(crop, 'F', (9, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, ink, 2)
    glyph = _legend_crop(crop)
    assert glyph is not None
    expected = background if background > ink else 255 - background
    assert np.median(glyph) == expected
    assert glyph.min() < np.median(glyph)


@pytest.mark.parametrize(('letter', 'lowercase'), [('I', False), ('L', False), ('i', True), ('l', True)])
def test_ambiguous_letters_use_case_and_printed_shape(letter, lowercase):
    mask = np.zeros((32, 32), np.uint8)
    mask[11 if letter == 'i' else 5:27, 10:14] = 255
    if letter == 'L':
        mask[23:27, 10:20] = 255
    if letter == 'i':
        mask[5:8, 10:14] = 255
    assert i_l_shape(mask, mask, lowercase=lowercase) == letter


def test_glyph_views_preserve_thin_uppercase_i():
    crop = np.full((64, 64), 235, np.uint8)
    crop[20:38, 30:32] = 40
    trace = {}
    assert glyph_views(crop, trace=trace) is not None
    assert i_l_shape(trace['mask'], trace['residual'], lowercase=False) == 'I'


@pytest.mark.parametrize(('second', 'confidence', 'expected'), [
    ('Q', 0.97, Reading('Q', 0.97)),
    ('G', 0.97, None),
    ('Q', 0.85, None),
])
def test_ocr_retry_requires_strong_agreement_on_both_views(second, confidence, expected):
    reader = EasyOCRKeycapReader.__new__(EasyOCRKeycapReader)
    reader.lock = Lock()
    tokens = iter([[(None, 'Q', 0.99)], [(None, second, confidence)]])

    def recognize(glyph, *, allowlist, **kwargs):
        assert allowlist in (ascii_letters, ascii_uppercase)
        return next(tokens, [])

    reader.reader = SimpleNamespace(recognize=recognize)
    crop = np.full((46, 48), 150, np.uint8)
    cv2.putText(crop, 'Q', (11, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, 240, 2)
    assert reader.retry(crop, crop, 0.80) == expected


@pytest.mark.parametrize(('second', 'score', 'minimum', 'expected'), [
    ('C', 0.93, 0.80, Reading('C', 0.93)),
    ('C', 0.79, 0.80, None),
    ('G', 0.93, 0.80, None),
    ('C', 0.93, 0.95, None),
])
def test_high_pass_retry_uses_active_minimum_with_agreement(monkeypatch, second, score, minimum, expected):
    reader = EasyOCRKeycapReader.__new__(EasyOCRKeycapReader)
    reader.lock = Lock()
    tokens = iter([[(None, 'C', 0.99)], [(None, second, score)]])
    reader.reader = SimpleNamespace(recognize=lambda *args, **kwargs: next(tokens))
    monkeypatch.setattr(positions, '_legend_crop', lambda crop: None)
    monkeypatch.setattr(positions, '_local_legend_crop', lambda crop: None)
    monkeypatch.setattr(positions, '_high_pass_legend_crop', lambda crop: crop)
    crop = np.full((32, 32), 180, np.uint8)
    assert reader.retry(crop, crop, minimum) == expected


def test_ocr_retry_reuses_glyph_when_enhanced_key_has_no_crop(monkeypatch):
    reader = EasyOCRKeycapReader.__new__(EasyOCRKeycapReader)
    reader.lock = Lock()
    crop = np.full((32, 32), 150, np.uint8)
    enhanced = np.full_like(crop, 200)
    glyph = np.full((20, 14), 180, np.uint8)
    cv2.putText(glyph, 'Q', (2, 15), cv2.FONT_HERSHEY_SIMPLEX, 0.5, 40, 1)
    monkeypatch.setattr(positions, '_prepare_legend', lambda image: glyph if image is crop else None)
    views = []

    def recognize(view, **kwargs):
        views.append(view)
        return [(None, 'Q', 0.98)]

    reader.reader = SimpleNamespace(recognize=recognize)
    assert reader.retry_shared_legend(crop, enhanced, 0.80) == Reading('Q', 0.98)
    assert len(views) == 2 and views[0] is glyph
    assert views[1].shape == glyph.shape and not np.array_equal(views[1], glyph)


def test_ocr_recrops_source_for_unread_keys_and_keeps_first_readings(monkeypatch):
    image, keys = board()
    source = cv2.resize(image, None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST)
    reader = EasyOCRKeycapReader.__new__(EasyOCRKeycapReader)
    original = [Reading('A', 0.96)] * 24 + [None, None]
    source_reads = [Reading('B', 0.99)] * 25 + [Reading('C', 0.94)]
    sizes = []

    def scripted_crops(reader, crops, minimum):
        sizes.append(crops[0].shape)
        return original if len(sizes) == 1 else source_reads

    monkeypatch.setattr(positions, 'read_keycap_crops', scripted_crops)
    monkeypatch.setattr(reader, 'infer_alphabet', lambda crops: None)
    monkeypatch.setattr(reader, 'retry_shared_legend', lambda *args, **kwargs: None)
    result = inspect_positions(image, np.diag([2., 2., 1.]), source.shape, list(keys.values()),
                               reader, source_image=source)
    assert len(sizes) == 2 and sizes[1][0] > sizes[0][0]
    assert result.checked_count == 25
    assert sum(check.reading == Reading('A', 0.96) for check in result.checks) == 24
    assert sum(check.reading == Reading('B', 0.99) for check in result.checks) == 1


def test_many_wrong_keys_survive_a_single_unreadable_cap():
    image, keys = board()
    swaps = {'Q': 'W', 'W': 'Q', 'A': 'Z', 'Z': 'A', 'B': 'N', 'N': 'B', 'T': 'Y', 'Y': 'T'}
    first = letters(keys, swaps)
    second = letters(keys, swaps | {'J': 'I'})
    result = inspect_positions(image, np.eye(3), image.shape, list(keys.values()), ScriptedReader(first, alternate=second))
    assert result.status == 'partial'
    assert result.checked_count == 25
    assert {d['keyLabel']: d['observedKeyLabel'] for d in result.defects()} == swaps


def test_missing_detector_label_and_readers_are_conservative():
    image, keys = board()
    keys['Q'].status = 'key_missing'
    readings = letters({k: v for k, v in keys.items() if k != 'Q'})
    frame = inspect_positions(image, np.eye(3), image.shape, list(keys.values()), ScriptedReader(readings))
    assert frame.checked_count == 25 and not frame.defects()
    absent = inspect_positions(image, np.eye(3), image.shape, list(keys.values()), None)
    assert absent.status == 'insufficient_evidence' and absent.checked_count == 0 and not absent.defects()


def test_project_box_uses_all_corners_and_clips():
    transform = np.array([[1., -0.2, 11], [0.1, 1, 3], [.002, .001, 1]])
    original = (5, 15, 25, 35)
    vertices = np.float64([[[5, 15], [25, 15], [25, 35], [5, 35]]])
    mapped = cv2.perspectiveTransform(vertices, transform)[0]
    expected = (*np.floor(mapped.min(axis=0)), *np.ceil(mapped.max(axis=0)))
    assert project_box(original, transform, (70, 70, 3)) == expected
    assert project_box(original, transform, (28, 18, 3)) == (*expected[:2], 18, 28)
    invalid = np.array([[1., 0, 0], [0, 1, 0], [1, 0, -10]])
    assert project_box(original, invalid, (100, 100, 3)) is None


@pytest.mark.parametrize('trusted_grid', [True, False])
def test_standalone_tries_source_grid_without_outer_frame(tmp_path, monkeypatch, trusted_grid):
    excluded = () if trusted_grid else ('Tab', 'Caps Lock', 'Left Shift', 'Q', 'A', 'Z')
    image, keys = board(excluded)
    monkeypatch.setattr(ContourFrameLocalizer, 'localize', lambda self, image: None)

    class Detector:
        def detect(self, _):
            return list(keys.values())

    payload = cv2.imencode('.png', image)[1].tobytes()
    reader = ScriptedReader(letters(keys, {'Q': 'W'}))
    worker = KeyboardWorker(output_dir=tmp_path, detector=Detector(), profile='ansi_qwerty',
                            reader=reader, model3_only=True)
    result, position = worker.inspect(payload)
    assert position.matched is trusted_grid
    assert result['keyboard']['detected'] is trusted_grid
    assert result['assets']['rectifiedKeyboardImage'] is None
    if trusted_grid:
        assert reader.calls == 2
        assert position.checked_count == 26
        assert result['defects'][0]['bbox']['x1'] == keys['Q'].x
        assert result['defects'][0]['keyLabel'] == 'Q'
    else:
        assert reader.calls == 0
        assert result['status'] == 'insufficient_evidence'


def test_standalone_retries_large_frame_and_projects_boxes_to_source(tmp_path, monkeypatch):
    image, keys = board()
    width = CONTOUR_RETRY_MAX_SIDE
    image = cv2.copyMakeBorder(image, 0, 0, 0, width - image.shape[1], cv2.BORDER_REPLICATE)
    large = cv2.resize(image, None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST)
    monkeypatch.setattr(ContourFrameLocalizer, 'localize', lambda self, image: None)
    sizes = []

    def detect(_, image):
        sizes.append(image.shape[1])
        return list(keys.values()) if image.shape[1] == width else []

    monkeypatch.setattr(ContourKeyDetector, 'detect', detect)
    reader = ScriptedReader(letters(keys, {'Q': 'A', 'A': 'Q'}))
    worker = KeyboardWorker(output_dir=tmp_path, profile='ansi_qwerty', reader=reader, model3_only=True)
    result, position = worker.inspect(cv2.imencode('.png', large)[1].tobytes())

    assert sizes == [2 * width, width]
    assert position.checked_count == 26 and reader.calls == 2
    assert result['assets']['rectifiedKeyboardImage'] is None
    assert result['summary']['needsReview'] is False
    wrong = {defect['keyLabel']: defect for defect in result['defects']}
    assert set(wrong) == {'Q', 'A'}
    assert wrong['Q']['observedKeyLabel'] == 'A'
    key = keys['Q']
    assert wrong['Q']['bbox'] == {
        'x1': 2 * key.x, 'y1': 2 * key.y, 'x2': 2 * (key.x + key.w), 'y2': 2 * (key.y + key.h),
        'coordinateSpace': 'source',
    }


def test_standalone_brightness_warning_allows_clear_keyboard(tmp_path):
    image, keys = board()
    source = cv2.copyMakeBorder(image, 0, 180, 0, 210, cv2.BORDER_CONSTANT, value=(255,) * 3)
    payload = cv2.imencode('.png', source)[1].tobytes()
    localizer = SimpleNamespace(localize=lambda _: RectifiedKeyboard(image, .99, np.eye(3)))
    detector = SimpleNamespace(detect=lambda _: list(keys.values()))
    reader = ScriptedReader(letters(keys))

    worker = KeyboardWorker(output_dir=tmp_path, localizer=localizer, detector=detector,
                            profile='ansi_qwerty', reader=reader, model3_only=True)
    result, position = worker.inspect(payload)
    assert position.checked_count == 26
    assert result['keyboard']['quality']['warnings']
    assert result['summary']['needsReview'] is False
    assert result['summary']['reasons'] == []

    baseline = KeyboardWorker(output_dir=tmp_path, localizer=localizer, detector=detector)
    assert baseline.analyze(payload)['status'] == 'insufficient_evidence'


def test_worker_http_schema_and_translated_overlay(tmp_path):
    jsonschema = pytest.importorskip('jsonschema')
    image, keys = board(('M',))
    x, y = 24, 31
    source = np.full((320, 860, 3), 119, np.uint8)
    source[y:y + image.shape[0], x:x + image.shape[1]] = image

    class Localizer:
        def localize(self, _):
            return RectifiedKeyboard(image, .99, np.array([[1, 0, x], [0, 1, y], [0, 0, 1]], dtype=float))

    class Detector:
        def detect(self, _):
            return list(keys.values())

    payload = cv2.imencode('.png', source)[1].tobytes()
    output = tmp_path / 'test-assets'
    reader = ScriptedReader(letters(keys, {'Q': 'W', 'W': 'Q'} | {'J': None}))
    worker = KeyboardWorker(output_dir=output, localizer=Localizer(), detector=Detector(),
                            profile='ansi_qwerty', reader=reader, model3_only=True)
    baseline = KeyboardWorker(output_dir=output, localizer=Localizer(), detector=Detector())
    assert 'positionCheck' not in baseline.analyze(payload)['keyboard']
    path = Path(__file__).resolve().parents[3] / 'contracts' / 'keyboard-inspection-result.schema.json'
    schema = json.loads(path.read_text(encoding='utf-8'))
    with Server(('127.0.0.1', 0), handler(worker)) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f'http://127.0.0.1:{server.server_port}'
        try:
            with urlopen(Request(f'{base}/analyze', data=payload), timeout=8) as response:
                value = json.load(response)
            jsonschema.validate(value, schema)
            assert value['status'] == 'completed' and value['hasDefect'] and value['summary']['needsReview']
            check = value['keyboard']['positionCheck']
            assert check['checkedKeys'] == 24
            slots = {slot['keyLabel']: slot for slot in check['slots']}
            assert len(slots) == 26
            assert slots['Q']['state'] == 'wrong_keycap' and slots['Q']['observedKeyLabel'] == 'W'
            assert slots['T']['state'] == 'read'
            assert slots['J']['state'] == 'unread' and 'observedKeyLabel' not in slots['J']
            assert slots['M']['state'] == 'unmatched'
            wrong = {d['keyLabel']: d for d in value['defects'] if d['type'] == 'wrong_keycap'}
            assert set(wrong) == {'Q', 'W'}
            assert len(value['defects']) == len(wrong)
            assert wrong['Q']['bbox']['x1'] == keys['Q'].x + x
            assert wrong['Q']['bbox']['y1'] == keys['Q'].y + y
            with urlopen(base + value['displayImage']['url'], timeout=8) as response:
                png = cv2.imdecode(np.frombuffer(response.read(), np.uint8), cv2.IMREAD_COLOR)
            assert png.shape == source.shape
            assert tuple(png[keys['Q'].y + y, keys['Q'].x + x]) == (0, 128, 255)
            with urlopen(base + value['assets']['keyPositionDebugImage'], timeout=8) as response:
                grid = cv2.imdecode(np.frombuffer(response.read(), np.uint8), cv2.IMREAD_COLOR)
            assert grid.shape == source.shape
            assert tuple(grid[keys['Q'].y + y, keys['Q'].x + x]) == (105, 103, 255)
            assert tuple(grid[keys['J'].y + y, keys['J'].x + x]) == (66, 193, 255)
            assert tuple(grid[keys['T'].y + y, keys['T'].x + x]) == (139, 205, 94)
            [unread] = value['assets']['unreadKeyCrops']
            assert unread['keyLabel'] == 'J'
            crops = {}
            for view in unread['views']:
                with urlopen(base + view['url'], timeout=8) as response:
                    crops[view['stage']] = cv2.imdecode(np.frombuffer(response.read(), np.uint8), cv2.IMREAD_GRAYSCALE)
            key = keys['J']
            expected_crop = cv2.cvtColor(source[key.y + y:key.y + y + key.h, key.x + x:key.x + x + key.w],
                                         cv2.COLOR_BGR2GRAY)
            assert np.array_equal(crops['crop'], expected_crop)
            assert np.array_equal(crops['contrast'], positions.letter_contrast().apply(expected_crop))
        finally:
            server.shutdown()
            thread.join(timeout=5)

def test_full_layout_tracks_nonletter_swaps_and_missing_slot(monkeypatch):
    image, keys = board(excluded=('7',))
    layout = match_ansi_layout(list(keys.values()), full_block=True)
    assert {s.label for s in layout} == set(keys)
    changes = {'2': '3', '3': '2', '[': ']', ']': '[', 'Tab': 'Enter', 'Enter': 'Tab'}
    votes = iter((changes.get(s.label, 'Shift' if s.label.endswith('Shift') else s.label), .96)
                 for s in SLOTS if s.label in keys)
    from keyboard_vision import main_block_ocr
    monkeypatch.setattr(main_block_ocr, 'read_cap', lambda *args: next(votes))
    check = inspect_positions(image, np.eye(3), image.shape, list(keys.values()), None,
                              profile=positions.FULL_PROFILE)
    slots = check.metadata(include_slots=True)['slots']
    assert len(slots) == 53 and check.checked_count == 52
    assert {s['keyLabel'] for s in slots if s['state'] == 'unmatched'} == {'7'}
    assert {d['keyLabel']: d['observedKeyLabel'] for d in check.defects()} == changes


def test_full_layout_symbol_pairs_and_modifier_aliases():
    from keyboard_vision.main_block_ocr import canonical
    for legend, key in (('@', '2'), ('{', '['), ('?', '/'), ('⇧', 'Shift'),
                        ('Return', 'Enter'), ('⇥', 'Tab'), ('⌫', 'Backspace'),
                        ('Caps lock', 'Caps Lock')):
        assert canonical(legend) == key


def test_full_layout_recovers_slots_only_from_aligned_grid():
    image, partial = board(excluded=('7',))
    _, aligned = board()
    _, shifted = board(left=54)
    frame = RectifiedKeyboard(image, 1., np.eye(3))
    initial = match_ansi_layout(list(partial.values()), full_block=True)
    grids = [(frame, list(shifted.values()), False, False), (frame, list(aligned.values()), False, False)]
    recovered = positions._recover_ansi_slots(initial, np.eye(3), image.shape, image.shape, grids)
    assert len(recovered) == 53
    seven = next(slot for slot in SLOTS if slot.label == '7')
    assert recovered[seven].center == aligned['7'].center
    assert all(recovered[slot] is key for slot, key in initial.items())


def test_primary_legend_filters_indicator_without_relabelling_punctuation(monkeypatch):
    from keyboard_vision import main_block_ocr

    crop = np.full((80, 120), 220, dtype=np.uint8)
    cv2.circle(crop, (15, 17), 3, 30, -1)
    cv2.putText(crop, 'Caps', (20, 58), cv2.FONT_HERSHEY_SIMPLEX, .65, 40, 2)

    def recognize(clean, reader, minimum):
        assert clean[17, 15] == 220
        assert np.any(clean[43:59] == 40)
        return 'Caps Lock', .96

    monkeypatch.setattr(main_block_ocr, 'read_cap', recognize)
    assert main_block_ocr.read_primary_legend(crop, None, .8) == ('Caps Lock', .96)
    monkeypatch.setattr(main_block_ocr, 'read_cap', lambda *args: ("'", .99))
    assert main_block_ocr.read_primary_legend(crop, None, .8) is None


def test_tall_i_stroke_can_break_disagreement_with_apostrophe():
    from keyboard_vision.main_block_ocr import single_letter_supported

    crop = np.full((80, 80), 220, dtype=np.uint8)
    crop[27:50, 37:40] = 40
    assert single_letter_supported(crop, 'I', ("'", .97))
    crop[34:50, 37:40] = 220
    assert not single_letter_supported(crop, 'I', ("'", .97))


def test_shape_recovers_diagonal_touching_standard_inset():
    from keyboard_vision import main_block_ocr

    crop = np.full((43, 67), 190, dtype=np.uint8)
    cv2.line(crop, (22, 9), (39, 38), 15, 2, cv2.LINE_AA)
    for view in (crop, main_block_ocr.enhance_keycap(crop)):
        mask = main_block_ocr.ink_mask(view)
        assert not mask.any()
        vote = main_block_ocr._shape_vote(view, mask, .8)
        assert vote is not None and vote[0] == 'Backslash'


@pytest.mark.parametrize(('height', 'symbol'), [(6, '.'), (9, ',')])
def test_short_low_mark_uses_native_aspect_ratio(height, symbol):
    from keyboard_vision import main_block_ocr

    mask = np.zeros((37, 37), dtype=np.uint8)
    mask[24:24 + height, 15:21] = 1
    assert main_block_ocr._punctuation_shape(mask) == symbol
    assert main_block_ocr._punctuation_shape(np.roll(mask, -15, axis=0)) is None


def test_offset_pair_separates_upper_left_and_lower_glyphs(monkeypatch):
    from keyboard_vision import main_block_ocr

    mask = np.zeros((44, 48), dtype=np.uint8)
    mask[2:11, 2:10] = 1
    mask[13:32, 18:28] = 1

    def read_pair(left, right, reader, minimum, *, offset):
        assert offset and minimum == .8
        assert cv2.boundingRect(left)[2:] == (8, 9)
        assert cv2.boundingRect(right)[2:] == (10, 19)
        return '2', .94

    monkeypatch.setattr(main_block_ocr, 'read_legend_pair', read_pair)
    assert main_block_ocr.read_offset_pair(mask, None, .8) == ('2', .94)
    assert main_block_ocr.read_offset_pair(mask[::-1].copy(), None, .8) is None


def test_unread_retry_abstains_when_methods_disagree(monkeypatch):
    from keyboard_vision import main_block_ocr

    crop = np.zeros((44, 48), dtype=np.uint8)
    reader = SimpleNamespace(_recognize_glyph=None)
    monkeypatch.setattr(main_block_ocr, 'read_cap', lambda *args: ('2', .95))
    monkeypatch.setattr(main_block_ocr, 'read_offset_pair', lambda *args: ('3', .96))
    assert main_block_ocr.retry_unread_cap(crop, reader, .8) is None


def test_outline_recovery_requires_a_real_face():
    image, keys = board()
    slot = next(slot for slot in SLOTS if slot.label == '4')
    fitted = match_ansi_layout(list(keys.values()), full_block=True)
    del fitted[slot]
    recovered = positions._recover_key_outlines(fitted, np.eye(3), image.shape, image)
    assert slot in recovered
    assert abs(recovered[slot].center[0] - keys['4'].center[0]) <= 2
    assert abs(recovered[slot].center[1] - keys['4'].center[1]) <= 2

    gray = image.copy()
    key = keys['4']
    gray[key.y:key.y + key.h, key.x:key.x + key.w] = 119
    assert slot not in positions._recover_key_outlines(fitted, np.eye(3), gray.shape, gray)


def test_contrast_read_requires_agreement_on_original_pair(monkeypatch):
    from keyboard_vision import legend_recovery, main_block_ocr

    crop = np.zeros((40, 40), np.uint8)
    monkeypatch.setattr(main_block_ocr, 'read_stacked', lambda *args: ('1', .91))
    monkeypatch.setattr(main_block_ocr, 'read_cap', lambda *args: ('1', .86))
    assert legend_recovery.recover_with_contrast(crop, object(), .8) == ('1', .86)
    monkeypatch.setattr(main_block_ocr, 'read_cap', lambda *args: ("'", .96))
    assert legend_recovery.recover_with_contrast(crop, object(), .8) is None


@pytest.mark.parametrize('grouped', [False, True])
def test_function_row_matches_by_geometry_without_shifting_a_missing_key(grouped):
    from keyboard_vision.function_row import FUNCTION_SLOTS, match_function_row

    image, keys = board()
    image = cv2.copyMakeBorder(image, 64, 0, 0, 0, cv2.BORDER_CONSTANT, value=(119, 119, 119))
    main_keys = [replace(key, y=key.y + 64) for key in keys.values()]
    main = match_ansi_layout(main_keys, full_block=True)
    row = []
    for index in range(13):
        gap = (index > 0) + .5 * (index >= 5) + .5 * (index >= 9) if grouped else 0
        row.append(KeyCandidate(round(22 + (index + gap) * 48), 28, 42, 26, 0, .95))
    assert match_function_row(image, main, main_keys + row) == dict(zip(FUNCTION_SLOTS, row))
    missing = match_function_row(image, main, main_keys + row[:3] + row[4:])
    expected = {} if grouped else {slot: key for index, (slot, key) in enumerate(zip(FUNCTION_SLOTS, row))
                                   if index != 3}
    assert missing == expected


def test_function_profile_keeps_main_block_when_top_row_is_absent():
    image, keys = board()
    position = inspect_positions(image, np.eye(3), image.shape, list(keys.values()), None,
                                 profile=positions.FUNCTION_PROFILE)
    slots = position.metadata(include_slots=True)['slots']
    assert len(slots) == 66
    assert all(slot['state'] == 'unmatched' for slot in slots[:13])
    assert all(slot['state'] == 'unread' for slot in slots[13:])


@pytest.mark.parametrize('prewarped', [True, False])
def test_model1_quad_perspective_handoff_to_model3_position_check(tmp_path, monkeypatch, prewarped):
    from jsonschema import Draft202012Validator
    from keyboard_vision import keyboard_api
    from keyboard_vision.quad_localizer import KeyboardQuad
    from shared_vision.perspective import correct_perspective

    rectified_board, keys = board()
    bh, bw = rectified_board.shape[:2]
    board_corners = np.float32([[0, 0], [bw - 1, 0], [bw - 1, bh - 1], [0, bh - 1]])
    dst_corners = np.float32([[80, 60], [900, 40], [930, 340], [50, 320]])
    board_to_source = cv2.getPerspectiveTransform(board_corners, dst_corners)
    source_to_board = np.linalg.inv(board_to_source)

    sh, sw = 400, 1000
    source = np.full((sh, sw, 3), 140, np.uint8)
    warped = cv2.warpPerspective(rectified_board, board_to_source, (sw, sh))
    mask = cv2.warpPerspective(np.full((bh, bw), 255, np.uint8), board_to_source, (sw, sh))
    source[mask > 0] = warped[mask > 0]

    if prewarped:
        quad = KeyboardQuad('detected', dst_corners, 0.92, [], {'source': 'yolo_seg'}, 5.0,
                            rectified_image=rectified_board, transform_matrix=source_to_board)
        detector_keys = list(keys.values())
    else:
        quad = KeyboardQuad('detected', dst_corners, 0.92, [], {'source': 'yolo_seg'}, 5.0)
        persp = correct_perspective(source, dst_corners, landscape=True)
        board_to_rect = persp.transform_matrix @ board_to_source
        detector_keys = []
        for k in keys.values():
            pts = np.float64([[[k.x, k.y], [k.x + k.w, k.y], [k.x + k.w, k.y + k.h], [k.x, k.y + k.h]]])
            mapped = cv2.perspectiveTransform(pts, board_to_rect)[0]
            x1, y1 = np.floor(mapped.min(axis=0)).astype(int)
            x2, y2 = np.ceil(mapped.max(axis=0)).astype(int)
            detector_keys.append(KeyCandidate(int(x1), int(y1), int(x2 - x1), int(y2 - y1), 0.0, 0.97))

    monkeypatch.setattr(keyboard_api, 'make_localizer', lambda: SimpleNamespace(localize=lambda _img: quad))
    payload = cv2.imencode('.png', source)[1].tobytes()
    swaps = {'Q': 'W', 'W': 'Q'}
    detector = SimpleNamespace(detect=lambda _roi: detector_keys)
    reader = ScriptedReader(letters(keys, swaps))

    worker = keyboard_api.KeyboardWorker(
        output_dir=tmp_path, detector=detector, profile='ansi_qwerty',
        reader=reader, model3_only=False,
    )
    response, position = worker.inspect(payload)

    assert response['status'] == 'completed'
    assert response['hasDefect'] is True
    assert response['localization']['status'] == 'detected'
    assert response['localization']['source'] == 'yolo_seg'
    assert response['keyboard']['positionCheck']['status'] == 'completed'
    assert response['keyboard']['positionCheck']['checkedKeys'] == 26
    assert response['assets']['rectifiedKeyboardImage'] is not None
    assert position is not None and position.checked_count == 26

    wrong = {d['keyLabel']: d for d in response['defects'] if d['type'] == 'wrong_keycap'}
    assert {k: v['observedKeyLabel'] for k, v in wrong.items()} == swaps
    for label in ('Q', 'W'):
        cx, cy = keys[label].center
        expected_pt = cv2.perspectiveTransform(np.float64([[[cx, cy]]]), board_to_source)[0][0]
        box = wrong[label]['bbox']
        assert box['coordinateSpace'] == 'source'
        assert box['x1'] <= expected_pt[0] <= box['x2']
        assert box['y1'] <= expected_pt[1] <= box['y2']

    schema_path = Path(__file__).resolve().parents[3] / 'contracts' / 'keyboard-inspection-result.schema.json'
    schema = json.loads(schema_path.read_text(encoding='utf-8'))
    Draft202012Validator(schema).validate(response)
