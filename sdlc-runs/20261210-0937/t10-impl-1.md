# t10 — Генератор эталонного набора E-2 (детерминированный, фиксированный seed)

## Статус: done

## Что сделано
- `tests/fixtures/benchmark_e2.py` — ядро генератора `generate(output_dir, *, seed=20261210, num_sources=20, min_minutes=5.0, max_minutes=30.0, sample_rate=22050, group_size=3, max_offset_seconds=45)`:
  - детерминированный синтез: `numpy.random.default_rng(seed)`, чирпы через `scipy.signal.chirp`, полосовой фильтр `butter`/`sosfilt`, PCM16 mono WAV;
  - валидация параметров (`ValueError`): num_sources<0, group_size<1, sample_rate∉{11025,22050}, max<min минут, max_offset_seconds<1;
  - группировка: `num_sources // group_size` полных групп вариантов (база + сдвинутые варианты) + остаток независимых источников; в группе непересекающиеся словари → негативные текстовые кейсы;
  - сдвиг вариантов: `_shift` (zero-pad/truncate), смещения — целые секунды ≤ max_offset_seconds;
  - выход: `e2-src-NNN.wav`, `ground_truth.json` (схема: sources[{id,file,group,role,duration_seconds,sha256,transcript}], expected_offsets[{a_id,b_id,offset_seconds,group}], seed, sample_rate и метаданные), `manifest.json` через `atomic_json`.
- `scripts/generate_benchmark_e2.py` — CLI (argparse): `--seed --sources --group-size --min-minutes --max-minutes --sample-rate --max-offset-seconds --output`.
- `tests/unit/test_benchmark_e2.py` — 12 тестов: побайтовая детерминированность wav и ground_truth.json при одном seed (sha256), различимость при разных seed, соответствие ground-truth смещений реально сдвинутому аудио (точная int16-проверка equality), 0 источников (пустой набор, валидный ground truth), минимальная длительность, валидация параметров, end-to-end прогон acoustic-движка (группы находятся, попарные расстояния смещений совпадают).

## Соглашение о смещениях
- Ground truth: `offset_seconds = start(b) − start(a)` (положительное = b начинается позже), как в docs/matching.md.
- Эмпирически установлено: членские `offset_samples` движка дают E(a)−E(b) = −(P(a)−P(b))·rate относительно ground truth (знак инвертирован; docs/matching.md L47 заявляет «positive means b starts later», но фактический порядок членов движка противоположен). Тест сделан конвенционно-устойчивым (сравнение попарных расстояний), генератор и движок не менялись. Замечание — вне задачи.

## Проверки
- `.venv/bin/python -m pytest tests/unit -x -q` → 424 passed, 28 subtests.
- `.venv/bin/python -m pytest -q` → 427 passed, 2 skipped, 28 subtests. Регрессий нет.

## Отклонения / примечания
1. `manifest.json` содержит `st_mtime_ns` (контракт `tests/fixtures/audio.py::manifest_for`) → не побайтово-детерминирован; задокументировано в docstring генератора. Контракт детерминированности: wav-байты + ground_truth.json.
2. Текстовый этап E-2 (негативные кейсы) требует transcripts из ground truth: синтетические тоны невосстановимы ASR, а FakeTranscriber не смотрит на контент. Генератор пишет `transcript` в ground truth, но не генерирует speech — это работа текстового этапа/ревью.
3. Файлы docs/CODEMAP.md, CONTRACTS.md, PROGRESS.md в проекте отсутствуют — не обновлялись.

## Изменённые файлы
- tests/fixtures/benchmark_e2.py (новый)
- scripts/generate_benchmark_e2.py (новый)
- tests/unit/test_benchmark_e2.py (новый)