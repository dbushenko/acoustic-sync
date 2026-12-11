# t06 — Артефакт text_matches и переиспользование: отчёт о реализации (impl-1)

## Что сделано

1. **JSON Schema артефакта** — `src/acoustic_sync/schemas/text_matches.json` (стиль как у `transcript.json`):
   `schema_version` (const "1.0"), `pairs` (`{a_id, a_start_s, a_end_s, b_id, b_start_s, b_end_s, similarity, metric}`, similarity 0..1),
   `statistics` (`window_count`, `comparison_count`, `pair_count`, `elapsed_seconds`), `parameters` (Tuple переиспользования:
   `min_similarity`, `metric`, `languages`, `window_seconds`, `overlap_seconds`, `max_pairs_per_source`, `ngram_size`, `candidate_limit`)
   и `reuse_key`.
2. **Валидация контрактов** — `src/acoustic_sync/contracts.py`: в `validate` добавлена ветка `text_matches` → `_validate_text_matches`:
   запрет `a_id == b_id`, времена `0 <= start_s <= end_s` с обеих сторон, similarity в 0..1, `statistics.pair_count == len(pairs)`.
   Неконечные значения отсеиваются существующим `finite()`-обходом.
3. **Модуль артефакта/кэша** — `src/acoustic_sync/textmatch/artifact.py` (новый):
   - `SourceTranscript` — вход границы (media_id, language, segments).
   - `source_input_hash` — SHA-256 от `[language, [[start_s,end_s,text],...]]`, сегменты сортируются → независимость от порядка.
   - `reuse_key(parameters, source_hashes)` — детерминированный ключ: SHA-256 hex от
     `json.dumps([schema_version, [min_similarity, metric, languages, window_seconds, overlap_seconds, max_pairs_per_source, ngram_size, candidate_limit], hashes(sorted)], separators=(",",":"))`.
     Формат задокументирован в docstring модуля и в `docs/json-contracts.md`.
   - `stage2_parameters` / `parameters_from_config` — валидируемый Tuple параметров из явных значений или `Config`
     (`min_similarity`, `max_pairs_per_source`, `text_window_seconds`, `text_overlap_seconds`).
   - `stage2_document` — чистая функция-граница: нормализация (R-011) → окна (`build_windows`, R-012) → `find_text_pairs` (t05) →
     документ, валидируемый `contracts.validate(kind="text_matches")`.
   - `stage2_run` — точка входа с переиспользованием (R-022): если артефакт на пути существует, валиден и его `reuse_key` совпадает
     с ключом от параметров + хешей входов — возвращается сохранённый (0 вызовов сравнения); иначе пересчёт, валидация,
     `protect_output` + `atomic_json`. Флаг `reuse=False` отключает чтение кэша.
   - `save_text_matches` / `load_text_matches` — атомарная запись с защитой вывода и чтение с валидацией.
4. **Экспорт** — `src/acoustic_sync/textmatch/__init__.py` дополнен новыми публичными именами.
5. **Тесты** — `tests/unit/test_text_matches_artifact.py` (новый, 21 тест/параметризация):
   - позитив: документ проходит `validate`; идеальные источники дают similarity 1.0; пустой вход/один источник — валидный пустой артефакт;
   - негатив: `a_id == b_id`, similarity вне 0..1, отрицательные времена, end < start, пустой metric/id, NaN (ValueError "finite"),
     отсутствие обязательных секций, рассогласование `pair_count`;
   - atomic roundtrip запись/чтение; `protect_output` блокирует алиас входа;
   - переиспользование: hit при тех же параметрах (spy на `find_text_pairs` — 0 повторных сравнений, inode/mtime файла не меняются),
     miss при смене порога/метрики(ngram)/окна/перекрытия/капа/candidate_limit и при изменении текста входа, `reuse=False` всегда пересчитывает;
   - детерминированность ключа: стабилен, независим от порядка источников, меняется при смене параметров/языка/состава входов.
6. **Документация** — `docs/json-contracts.md`: добавлена секция `text_matches` (структура, правила валидации, формат ключа).
   `docs/CODEMAP.md`/`docs/CONTRACTS.md`/`docs/PROGRESS.md` в проекте нет — не создавались.

## Проверки

- `.venv/bin/python -m pytest tests/unit -x -q` — 381 passed (+28 subtests), 0 failed.
- `.venv/bin/python -m pytest -q` (полный) — **384 passed, 2 skipped** (2 skip — существующие, не связаны с задачей), 28 subtests passed.
- Ручной smoke: `stage2_run` с двумя идентичными источниками → 1 пара, ключ стабилен.

## Требования

- R-017: артефакт `text_matches` со `schema_version`, парами R-017 (`a_id != b_id` на уровне схемы и контракта), временами в секундах шкалы источника (R-003), статистикой (окна, сравнения, пары, время этапа), порогом и метрикой в `parameters`; запись атомарная (`contracts.atomic_json`), валидация через `contracts.validate`, защита вывода `storage.protect_output` — как у существующих артефактов.
- R-022 (часть этапа 2): сохранённый артефакт переиспользуется только при совпадении параметров-ключа (порог, метрика, окно, перекрытие, кап, лимит кандидатов, языки) и хешей входных расшифровок; смена любого компонента — miss/пересчёт. Формат ключа задокументирован (см. выше).

## Отклонения / замечания

- В задании «atomic_json в storage.py» — фактически `atomic_json` живёт в `contracts.py` (использован как есть, storage.py не менялся).
- `languages` в `parameters` проставляется из фактических языков источников (детерминированно, отсортировано) — явно переданный список перезаписывается, чтобы ключ всегда отражал реальность.
- `candidate_limit`/`ngram_size` не входят в `Config` (задание t05 задало дефолты в `find_text_pairs`); параметризация доступна через явные значения `stage2_parameters`, из конфига берётся то, что в нём есть.
- Интеграция в pipeline/CLI (вызов этапа 2 из раннера) — отдельный фрагмент (t07+); здесь предоставлена функция-граница.