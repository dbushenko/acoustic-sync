# t02 — реализация отсева по `min_support`, единого гейта `confidence`, диагностики и статистики

## Изменения кода

### `src/acoustic_sync/matching/confidence.py`
- Импортирована константа `DEFAULT_MIN_SUPPORT` из `acoustic_sync.config`.
- Подпись: `confidence(candidate, verification, minimum_overlap=1.0, min_support=DEFAULT_MIN_SUPPORT)`;
  прежние параметры и их порядок сохранены, новый параметр добавлен последним.
- Support-гейт: `if support < min_support or ...` — литерал `8` удалён; других источников порога
  в модуле нет. Веса/пороги/условия ambiguity и span/overlap не изменены.

### `src/acoustic_sync/matching/tasks.py`
- `match_reference()` читает `min_support = payload["min_support"]` один раз.
- До вызова `refine()` отсеиваются кандидаты с `candidate["support"] < min_support`:
  `cancel.check()` выполняется до проверки отсева и между кандидатами сохраняется; отсев не
  обращается к WAV/файлам.
- Запись пропущенного кандидата по 5.1: top-level `a_id`, `b_id`, `a_stream`, `b_stream`,
  `offset_samples` = голосованный `candidate["offset_samples"]`, `confidence=0.0`,
  `accepted=False`, `reason="insufficient_evidence"`, `offset_seconds = offset/sample_rate`,
  `evidence = {**candidate, verified=False, reason="insufficient_evidence",
  verification_skipped=True}`. `confidence()` для пропущенного не вызывается; полей проверки и
  `score_components` в `evidence` нет; `refine()` не вызывается.
- Для непропущенных кандидатов: `refine()` как раньше, `confidence(candidate, evidence,
  payload["min_overlap"], min_support=min_support)`; состав записи/evidence прежний,
  `verification_skipped` не появляется.
- Счётчик `skipped` увеличивается по факту пропуска (не по `reason`).
- Результат потока дополнен полем `skipped_low_support_candidates`; `hypotheses`, порядок записей
  и вычисление `alternative_support` (в `candidates.py`) не изменены.

### `src/acoustic_sync/matching/engine.py`
- В payload каждого потока добавлено `"min_support": config.min_support` рядом с `min_overlap` и
  `confidence_threshold`.
- В родителе `match()` счётчики результатов суммируются в цикле по `stream_id`
  (`skipped_low_support`), порядок записей в `matches` прежний (stream_id + порядок кандидатов).
- В `statistics` всегда добавлен целочисленный `skipped_low_support_candidates` (в том числе 0);
  остальные ключи не изменены. `config.min_support` попадает в `sync_map.config` через
  существующий `config.to_dict()` (t01).
- Схемы, `contracts.py`, `candidates.py`, `refinement.py`, `alignment_graph.py`, формат кэша,
  CLI, web не изменялись. `schema_version` остаётся `"1.0"`.

## Тесты
- Новый `tests/unit/test_min_support.py` (35 тестов):
  - границы `refine()`/отсева: 4/3, 4/4, 5/4, 5/5, 7/7, 8/7, 8/8, 8/9, 9/8, 9/9, 100000;
  - форма пропущенной записи (точный состав ключей, отсутствие полей проверки и
    `score_components`, голосованный сдвиг, `offset_seconds`), `confidence()` не вызывается;
  - непропущенная запись: прежние поля, `score_components`, отсутствие `verification_skipped`;
  - проверенный кандидат с `reason="insufficient_evidence"` (малый overlap) не считается
    пропущенным и сохраняет поля проверки;
  - `min_overlap=0.001` и `confidence_threshold=0` не обходят отсев;
  - смешанная пара: `alternative_support` сильного/слабого сохраняется, слабый пропущен;
    пара только из слабых не вызывает `refine()`;
  - пустой пересчёт (`anchor_positions=[]`) использует итоговый `support`;
  - offset_seconds при 11025 и 22050;
  - `cancel.check()` между кандидатами (отмена файлом после первого `refine`);
  - `confidence()`: default == `DEFAULT_MIN_SUPPORT`, явный порог 7/9, порядок параметров;
    статическая проверка отсутствия `support < 8` и наличия `support < min_support`;
  - движок: пороги 4/5/8/9/100000 с подменой `candidates`/`refine` — счётчик 0/1/2/3/4,
    форма записей, `validate(sync, "sync_map")`, `accepted_matches` 4/3/2/1/0;
  - payload содержит `min_support` (через обёртку `engine.run_tasks`), ключ статистики есть при
    0 пропусков, `sync_map.config["min_support"] == 8`;
  - `workers=1` vs `workers=2`: идентичные `matches`, `groups`, `unmatched_clips`, счётчик;
  - кэш: холодный/тёплый одинаковы; смена порога 8→100000 не меняет ключи/файлы кэша, даёт
    cache hits=2; поля кандидатов совпадают, пропущенные сохраняют голосованный сдвиг (кратен 512);
  - characterization при `min_support=4`: 0 пропусков, полная диагностика (`overlap_seconds`,
    `verification_windows`), группа формируется;
  - старый sync_map без `config.min_support`, ключа статистики и `verification_skipped` валиден,
    `schema_version == "1.0"`.
- Существующие тесты не ослаблялись и не изменялись (t01-изменения в `test_contracts.py`
  сохранены); `tests/unit/test_matching.py` остался без правок и проходит с новым default.

## Команды и результаты
- `.venv/bin/python -m pytest tests/unit/test_matching.py tests/unit/test_min_support.py -q`
  → `44 passed in 10.29s` (exit 0).
- `.venv/bin/python -m pytest tests/unit/test_fingerprint_cache.py tests/unit/test_contracts.py -q`
  → `88 passed in 6.33s` (exit 0).
- Проверка падения на исходной ревизии: отдельный git worktree на HEAD + только t01 `config.py`
  + новый `test_min_support.py`: `34 failed, 1 passed` (падают новые проверки порога, формы
  записи, счётчика, payload, кэша и совместимости). Worktree удалён; рабочая копия не откатывалась.
- `.python -m pytest tests/unit/test_min_support.py -q` → `35 passed in 6.58s`.

## Риски/замечания
- `match_reference()` теперь требует ключ `min_support` в payload (как раньше требовал
  `min_overlap`/`confidence_threshold`); внешние вызовы, собирающие payload вручную, должны его
  добавить. `engine.match()` всегда его передаёт.
- В `evidence` проверенного кандидата `offset_samples` по-прежнему перезаписывается уточнённым
  сдвигом из `refine()` (существующее поведение); у пропущенного — голосованный сдвиг.
- Контрольный прогон 432/407/25/18/6/2 и 326/277 — уровень t09/замера (R-013); юнит-уровень t02
  подтверждает механику порога, формы и счётчика.
- UI/CLI/документация/схемы не тронуты (вне области t02).
