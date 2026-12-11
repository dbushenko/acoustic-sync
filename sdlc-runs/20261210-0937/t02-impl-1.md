# t02 — реализация ASR за интерфейсом + кэш расшифровок LRU (отчёт)

## Статус: done

## Что сделано

### 1. ASR за интерфейсом (`src/acoustic_sync/asr/`)
- `base.py` — абстрактный `Transcriber` с методом `transcribe(audio_path) -> TranscriptionResult`;
  dataclasses `TranscriptionResult` (language, duration_seconds, segments), `Segment`
  (start_s/end_s/text/words), `Word`; константы движков; `warn_unexpected_language`
  (R-009: язык ≠ ru/en → warning в лог, работа продолжается).
- `faster_whisper_backend.py` — `FasterWhisperTranscriber` (engine="faster-whisper"):
  модель/устройство/compute_type из Config (`asr_model`, `asr_device`, int8 по умолчанию),
  `language="auto"` → `language=None` (движок определяет сам, определённый язык фиксируется
  в артефакте на этапе t03). Импорт `faster_whisper` — ленивый: без пакета модули,
  сборка и тесты не ломаются (R-008); при создании бэкенда без пакета — понятный
  `ImportError` с подсказкой об установке extra.
- `fake.py` — детерминированный `FakeTranscriber` (R-010/R-030): вывод зависит только от
  параметров конструктора, счётчик `calls` для тестов кэша.
- `__init__.py` — фабрика `create_transcriber(config)`: `"off"` → None,
  `"faster-whisper"` → бэкенд, неизвестный режим → ValueError; экспорт публичных имён.

### 2. Кэш расшифровок LRU (`src/acoustic_sync/asr/cache.py`)
- Ключ (sha256 hex): `(resolved path, size, mtime_ns, sample_rate, engine, model,
  language, schema_version)` — по R-005/плану (size+mtime файла-источника и др.),
  изменение любого компонента → miss. Выбор «size+mtime+path», а не хэш контента,
  задокументирован в docstring модуля.
- Хранилище: `<cwd>/.acoustic-sync-cache/transcripts/<key>.json` — дефолт `Config.cache_dir`
  изменён в `config.py` с `~/.cache/...` на путь из задания (`<рабочий каталог>/.acoustic-sync-cache/transcripts`),
  вне tmp_audio ранов → выживает после `cleanup_temp` (R-006).
- Запись атомарная (`contracts.atomic_json`), чтение валидируется `contracts.validate(kind="transcript")`;
  битая запись → miss + удаление файла.
- LRU-эвикция по суммарному байтам: порядок — mtime файла записи (обновляется на hit),
  при превышении `cache_limit_bytes` удаляются старые, пока сумма ≤ лимита; 0 = безлимитно.
  Методы: `get`, `put`, `clear` (удаляет только `*.json` внутри каталога кэша — медиа не трогает),
  `total_bytes`, счётчики `hits`/`misses` (для R-029), `from_config`.

### 3. CLI (`src/acoustic_sync/cli.py`)
- Новая команда `clear-cache` (план t02): чистит только записи кэша, медиа не трогает,
  `cleanup_owned` не нарушает; опция `--cache-dir`.
- `doctor` дополнен блоком `asr`: mode/model/device/language, версия библиотеки,
  available, cache_dir/enabled/limit (отсутствие faster-whisper не влияет на код возврата).

### 4. Зависимости
- `pyproject.toml`: extra `asr = ["faster-whisper==1.2.1"]`; маркер pytest `asr`.
  Базовые зависимости не меняются — решение: faster-whisper остаётся опциональным
  (R-008), ленивый импорт.
- Новый `requirements/asr.txt`: `-r runtime.txt` + точное замораживание замыкания
  faster-whisper 1.2.1 (av, ctranslate2, filelock, flatbuffers, fsspec, hf-xet,
  huggingface-hub, onnxruntime, protobuf, PyYAML, tokenizers, tqdm).
- `requirements/runtime.txt` не изменён (базовая установка остаётся ASR-free).

### 5. Тесты
- `tests/unit/test_asr.py` (18 тестов): детерминированность ключа и инвалидация по каждому
  компоненту; hit/miss; счётчики; eviction по байтовому лимиту; 0 = безлимит; disabled-кэш;
  битая запись; валидация на put; clear только записей; выживание после удаления run-каталога;
  абстрактность `Transcriber`; детерминированность и счётчик FakeTranscriber; режимы фабрики;
  импорт без faster-whisper (monkeypatch sys.modules) + понятный ImportError; warning для
  языка ≠ ru/en; дефолтный каталог кэша вне tmp_audio.
- `tests/integration/test_asr_faster_whisper.py` — маркер `asr`, skip по умолчанию;
  при `ACOUSTIC_SYNC_RUN_ASR=1`: реальный прогон (tiny-модель через env), структура и
  валидация документа, детерминированность (R-010); плюс тест, что stage-логика работает
  с двойником без движка. Реальный прогон в этом отчёте не выполнялся (сеть/веса модели).

### 6. Документация
- `docs/architecture.md`: абзац о границе ASR, кэше и команде clear-cache в разделе Stage contracts.
- docs/CONTRACTS.md, docs/CODEMAP.md, docs/PROGRESS.md в проекте отсутствуют — не создавались.

## Изменённые файлы
- новые: `src/acoustic_sync/asr/{__init__,base,fake,faster_whisper_backend,cache}.py`,
  `tests/unit/test_asr.py`, `tests/integration/test_asr_faster_whisper.py`, `requirements/asr.txt`
- изменены: `src/acoustic_sync/config.py` (DEFAULT_CACHE_DIR), `src/acoustic_sync/cli.py`
  (clear-cache, doctor), `pyproject.toml` (extra asr, маркер), `docs/architecture.md`

## Проверки
- `.venv/bin/python -m pytest tests/unit -x -q` → 250 passed (+ новые 18), 0 failed
- `.venv/bin/python -m pytest -q` → 252 passed, 2 skipped (asr-интеграционные, skip по умолчанию),
  28 subtests passed
- CLI smoke: `acoustic-sync clear-cache` → `{"removed_entries": 0, ...}`; `acoustic-sync doctor`
  содержит блок `asr` (available=true, library_version=1.2.1)

## Отклонения от задания
- Дефолтный каталог кэша: `<cwd>/.acoustic-sync-cache/transcripts` (как в задании); t01-дефолт
  `~/.cache/...` заменён — существовавшие тесты t01 не затронуты (проверено полным прогоном).
- Ключ кэша включает resolved path дополнительно к компонентам R-005 (требование приёмки
  «изменение пути → miss»); superset спецификации, задокументировано.
- faster-whisper не добавлен в runtime.txt — намеренно (опциональный extra).
