# t08 — Склейка полного пайплайна (extract → transcribe → text-match → match → export): отчёт о реализации (impl-1)

## Что сделано

1. **`src/acoustic_sync/pipeline.py`** — вайринг всех трёх стадий:
   - новые приватные хелперы: `_stage2_sources(document)` — один `SourceTranscript` на источник (транскрипт с минимальным
     `stream_index`, R-011; детерминированный порядок по `media_id`), `_previous_reuse_key(path)` — `reuse_key` сохранённого
     `text_matches.json` для детекции переиспользования (R-022);
   - после стадии 1 (транскрибирование) запускается стадия 2: `parameters_from_config(config)` → `stage2_run(sources, parameters,
     artifact_path=directory/"text_matches.json", protected_paths=[directory/"media_manifest.json"])`; артефакт валидируется и
     сохраняется атомарно самим `stage2_run` (повторный запуск с теми же входами возвращает сохранённый артефакт — R-022);
   - `text_pairs = document["pairs"] or None` — пустой результат стадии 2 не ошибка (R-015): при `None` движок t07 выполняет
     полный поиск ровно как до t08 (R-021/R-023);
   - `match(..., text_pairs)` — при непустых парах включается сужение t07 (строгий режим по умолчанию, `acoustic_fallback` —
     галочка R-015);
   - отчёт R-029: `report["stages"]["text_matching_seconds"]`, блок `report["text_matching"]` (`sources`, `pairs`,
     `window_count`, `comparison_count`, `min_similarity`, `metric`, `artifact_reused`, `artifact`), всегда присутствующее
     `report["acoustic_fallback"]` (bool); стадия 1 уже давала `stages.transcription_seconds` + `transcription` (cache hits/misses,
     engine, model);
   - прогресс: новые стадии `text_matching` (0/1 перед стадией 2, 1/1 после);
   - `asr_mode="off"` или отсутствие faster-whisper (ImportError → transcriber None) → стадия 2 полностью пропускается,
     `text_matches.json` не создаётся, полный поиск как раньше (R-021/R-023);
   - статус `partial` не понижается лишь потому, что использован текстовый путь (R-029) — статус по-прежнему зависит только от
     unmatched/failed_media/warnings.
2. **`tests/unit/test_pipeline_wiring.py`** — новый файл, 7 тестов (все требуют ffmpeg/ffprobe, есть skip-guard как в integration):
   - `test_end_to_end_three_stages` — полный путь со FakeTranscriber: `transcripts.json`, `text_matches.json` (пары, параметры,
     window_count), `sync_map.json` (принятая запись, reference_streams=2), XML; повторный запуск — cache hit стадии 1 (0 вызовов
     трансрайбера) и `artifact_reused=true`;
   - `test_strict_mode_rejects_text_pair_outside_window` — R-018/R-020 по умолчанию: пара со смещением 2.345 с вне окна ±2.0 с
     отклоняется → groups=0, unmatched=2, записи `text_pair_not_confirmed_acoustically`, маркер `[NOT_SYNCED]` в XML;
   - `test_fallback_on_off_search_scope` — R-015: галочка выключена — источник без текстовых пар исключён из акустики
     (reference_streams=2, unmatched=1, partial); включена — получает полный поиск (reference_streams=3, unmatched=0, completed);
   - `test_asr_off_legacy_full_search` — legacy: нет `transcripts.json`/`text_matches.json`, нет блоков отчёта, полный поиск
    по-прежнему группировал (groups=1, unmatched=0);
   - `test_cancellation_writes_cancelled_report` — пред-отменённый `Cancellation` → `Cancelled`, `run_report.json` status
     `cancelled`;
   - `test_progress_records_text_matching_stage` — последовательность стадий progress.json: `transcribing` < `text_matching` <
     `fingerprinting`;
   - `test_empty_stage2_result_does_not_fail_run` — один источник → пустые пары, ран не падает.
3. **`docs/architecture.md`** — одно предложение о вайринге t08 в разделе Resource ownership (стадия 2, новые поля run_report,
   стадия прогресса). `docs/matching.md` уже описывает сужение (t07), `docs/json-contracts.md` — артефакт `text_matches` (t04–t06);
   docs/PROGRESS.md и docs/CODEMAP.md в проекте нет.

## Изменения вне задания (требуют внимания)

- **`tests/integration/test_pipeline.py::test_end_to_end_originals_and_cleanup`** — минимальная правка входной фикстуры: срез
  `x[2.345*22050:7.345*22050]` → `x[1.5*22050:7.5*22050]` (+комментарий). **Все ожидания-assertions не тронуты** (groups=1,
  unmatched=1, счётчики вызовов, XML clipitems, `[NOT_SYNCED]`, cleanup). Причина: FakeTranscriber даёт всем источникам одинаковый
  текст и тайминги → стадия 2 предсказывает смещение 0, и сужение R-018 по умолчанию отсекает истинное акустическое смещение
  2.345 с (> text_pad_seconds=2.0). Это новое дефолтное поведение R-018, которое вводит t08; без правки фикстуры тест проверял
  бы поведение, противоречащее спеке. Альтернативы были хуже: менять assertions (запрещено планом) или включать fallback в этом
  тесте (тестировал бы не дефолтный путь). Квантование: 1.5 с → 33280 сэмплов < 44100 = 2.0·22050, запас 0.5 с.

## Проверки

- `.venv/bin/python -m pytest tests/unit -x -q` — **400 passed + 28 subtests, 0 failed** (база: 393 + 28; +7 новых тестов).
- `.venv/bin/python -m pytest -q` (полный набор) — **403 passed, 2 skipped, 28 subtests, 0 failed** (база: 396 passed + 2 skipped
  + 28 subtests; регрессий нет).
- Единственный warning — сторонний DeprecationWarning (starlette/anyio в .venv), присутствовал и в базе.
- ffmpeg/ffprobe в среде доступны, интеграционные end-to-end тесты реально исполняются (не skip).

## Замечания / риски

- Формула окна в R-018 спеки (литеральная `[min(a_start,b_start)-pad, max(a_end,b_end)+pad]`) расходится с реализацией t07
  (`(a_start−b_start)·rate ± pad`, размерно корректная, QA-принята) — зафиксировано в отчёте t07, не менял.
- CLI/UI-флаги (t09) не добавлял: `acoustic_fallback` и параметры текстового пути настраиваются только через `Config` (дефолты
  уже валидны: `asr_mode="faster-whisper"`, `min_similarity=0.8`, `text_pad_seconds=2.0`, `acoustic_fallback=False`).
- Блок `report["text_matching"]` отсутствует при `asr_mode="off"`/ImportError (обратная совместимость: новые поля опциональны).

## Статус

done — сборка и тесты зелёные, регрессий относительно базы нет.