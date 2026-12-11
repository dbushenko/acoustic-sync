# t03 — Интеграция этапа 1 в pipeline: статусы, отмена, прогресс — отчёт реализации

## Status: done

## Что сделано
Этап расшифровки встроен в `pipeline.run` между extraction и match:
для каждого источника со статусом != `error` и хотя бы одним референсом
(R-001). Отказ ASR по источнику изолирован: источник уходит в
`run_report.failed_media` как `{file_path, error}`, прогон продолжается и
получает статус `partial` (R-007). Отмена — кооперативная: `cancel.check()`
перед каждым источником и каждым референсом, при отмене прогон получает
статус `cancelled` как и раньше. `progress.json` получает `stage=transcribing`
с `completed/total` (R-023). Wall-clock этапа — `run_report.stages.transcription_seconds`
(задел R-029).

## Изменённые файлы
- `src/acoustic_sync/asr/stage.py` — новый: `transcribe_stage(manifest, config,
  transcriber, cache, cancel=None, progress=None)`; пул воркеров
  `ThreadPoolExecutor(config.workers)` по образцу extraction; записи собираются
  в порядке манифеста; кэш — одна валидированная transcript-документная запись
  на источник (ключ из path/size/mtime_ns/source sample_rate/engine/model/
  language/schema_version — без изменений `cache.py`, R-005); неуспешный
  источник не кэшируется (повтор при следующем прогоне).
- `src/acoustic_sync/pipeline.py` — параметр `run(..., transcriber=None)`;
  после extraction и guard "No readable media" запускается этап: transcriber
  либо задан явно (тестовый шов), либо строится `create_transcriber(config)`;
  `ImportError` при construction → warning + пропуск этапа (R-008);
  `asr_mode="off"` → этап полностью пропускается (нет `transcripts.json`,
  нет ключа `transcription`). В отчёт добавлены `stages.transcription_seconds`,
  `transcription` {sources, cache_hits, cache_misses, engine, model, artifact};
  ASR-отказы объединяются с существующим `failed_media`.
- `src/acoustic_sync/asr/__init__.py` — экспорт `transcribe_stage`.
- `src/acoustic_sync/web/jobs.py` — `transcripts.json` в `ARTIFACTS`
  (веб-раннер копирует артефакт в artifacts джобы).
- `tests/unit/test_transcribe_stage.py` — новый (9 тестов): покрытие
  источников с референсами + пропуск error/no-audio; прогресс `transcribing`
  с completed/total; изоляция ошибки одного источника; неуспешный источник не
  кэшируется; отмена из трансрайбера и до первого референса; cache-hit
  повторного прогона; miss при изменении mtime; pipeline-level `cancelled`
  без ffmpeg; `asr_mode="off"` пропускает этап.
- `tests/integration/test_pipeline.py` — e2e: инъекция `FakeTranscriber` +
  явный `cache_dir` (иначе дефолтный кэш писался бы в cwd на импорте),
  проверки `transcripts.json`/`report["transcription"]`/`failed_media == []`;
  новый e2e-тест: ошибка ASR на 1 из 3 источников → `partial`, причина в
  `failed_media`, остальные транскрибированы.
- `docs/architecture.md` — схема потока, описание `transcribe_stage`,
  новые ключи отчёта/артефакт/стадия прогресса.

## Результат тестов
- `.venv/bin/python -m pytest tests/unit -x -q` → **259 passed**, 28 subtests
  passed (было 250 до фрагмента; +9 новых).
- `.venv/bin/python -m pytest -q` → **262 passed, 2 skipped** (2 skip —
  существующие гейтированные `test_asr_faster_whisper.py`, не регрессия).

## Покрытые требования
- R-001: все источники с референсами расшифровываются; error/no-audiosources
  пропускаются и видны в отчёте как раньше.
- R-007: ошибка ASR одного источника не роняет прогон; причина в
  `run_report.failed_media`; статус `partial` через существующий путь.
- R-023: `progress.json` получает `stage=transcribing` с completed/total
  (в задании фигурировало имя "transcribe" — использовано значение spec
  `transcribing`; spec приоритетнее).
- R-029 (часть): `stages.transcription_seconds` + `transcription`-сводка
  (cache hits/misses, engine, model).
- R-008: отсутствие `faster-whisper` не ломает путь — `ImportError` ловится,
  этап пропускается с warning; `asr_mode="off"` отключает этап.
- R-005: кэш переживает прогон без `--keep-temp` (ключ по исходному файлу,
  не по recreated reference WAV); проверено тестом hit на повторном прогоне.

## Отклонения/примечания
- Гранулярность кэша — на источник (один документ на файл), а не на поток:
  это точно соответствует задокументированному набору компонентов ключа
  (path, size, mtime_ns, sample_rate, engine, model, language, schema_version)
  без изменения `cache.py`; коллизия мультитековых источников исключена.
- `device` в записях транскриптов не проставляется (опционально по схеме;
  `FakeTranscriber` его не несёт) — заполнение реальным engine отложено до
  фрагмента, использующего faster-whisper напрямую.
- Лишнее чтение сверх ориентира: `tests/fixtures/audio.py`,
  `tests/integration/test_pipeline.py`, `runtime.py` (Cancellation.check),
  `docs/*` — для точечных правок контрактов и тестов.
