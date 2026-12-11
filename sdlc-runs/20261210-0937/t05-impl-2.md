# t05 — реализация: исправление по замечаниям QA (итерация 2)

Фрагмент: t05, итерация 2 (verdict QA: fix, 1 blocker + 3 minor). Дата: 2026-12-10.
Статус: **done** — все находки F-01..F-04 закрыты.

## Исправления

### F-01 (blocker) — AttributeError при переполнении постинг-листа

`src/acoustic_sync/textmatch/index.py:77`: `self._ignored_grams += 1` →
`self._ignored_gram_count += 1` (атрибут определён как `_ignored_gram_count`,
строки 45/57-59). До фикса при >100 постингах одной n-граммы — crash
`AttributeError`, роняющий весь `find_text_pairs`.

Добавлены 2 теста, которые падали до фикса (проверено запуском: оба fail с
`AttributeError: 'NgramIndex' object has no attribute '_ignored_grams'` на
неисправенном коде):

- `test_index_posting_list_overflow_does_not_crash` — уровень `NgramIndex`:
  120 записей с общим gram, проверка `ignored_gram_count > 0` и работоспособности
  `candidates` после переполнения;
- `test_find_pairs_posting_overflow_scenario_does_not_crash` — end-to-end репро-
  сценарий QA: 50 источников × 10 окон идентичного текста через `find_text_pairs`,
  проверка отсутствия crash, `window_count == 500`, пар `a_id != b_id`, sim = 1.0.

### F-03 (minor) — недетерминированность порядка при совпадении ключа

`src/acoustic_sync/textmatch/pairs.py`, `_match_order_key`: ключ расширен до
полного тотального порядка `(-similarity, a_start, a_end, b_id, b_start, b_end,
a_id)` — покрывает все поля run'а, поэтому два различных run всегда сравниваются
неравно и порядок больше не зависит от итерации set / PYTHONHASHSEED. Ключ
используется и в пер-сорсовом ранжировании `_cap_per_source`, и в финальной
сортировке. Проверено прогоном теста тай-брейков с PYTHONHASHSEED=0/12345/999 —
стабильно.

### F-04 (minor) — дизъюнктивная проверка в тесте сортировки

`tests/unit/test_textmatch.py`, `test_find_pairs_sorted_by_similarity_then_tiebreaks`:
заменена на точное ожидание полного порядка
`[("s_a","s_b"), ("s_a","s_c"), ("s_b","s_c")]` (sim desc; при равенстве
resolution по a_id благодаря тотальному ключу F-03).

### F-02 (minor) — объединение по любой стороне шире буквального R-016

Оставлено as-is с явной фиксацией отклонения в module docstring
`pairs.py` (шаг 4): объединение срабатывает при пересечении любой стороны пары —
строго более широкое поведение относительно буквального чтения R-016 («окна
одного источника»). Решение сознательное: спека допускает двойное прочтение,
поведение закреплено тестами (`test_find_pairs_merges_via_shared_b_window`,
`test_find_pairs_touching_windows_of_both_sides_merge_to_one`), а сужение до
A-стороны сломало бы существующий зафиксированный контракт и перестало бы
схлопывать tiled-окни в одно предсказание (больше пар на выходе). Требуется решение владельца
спеки: зафиксировать в R-016 формулировку «пересекающиеся окна любой стороны
пары» либо инициировать сужение поведения отдельной итерацией.

## Изменённые файлы

- `src/acoustic_sync/textmatch/index.py` (F-01: 1 строка)
- `src/acoustic_sync/textmatch/pairs.py` (F-03: ключ тотального порядка;
  F-02: документированное отклонение в docstring)
- `tests/unit/test_textmatch.py` (F-01: +2 теста; F-04: строгий порядок;
  импорт `MAX_POSTINGS_PER_NGRAM`)

Out-of-scope изменений нет. `config.py`, `scripts/benchmark_textmatch.py`,
`similarity.py` не менялись (находок к ним нет).

## Проверки

| Команда | Результат |
|---|---|
| `.venv/bin/python -m pytest tests/unit -x -q` | **352 passed, 28 subtests** (база t05-ит1: 350 → +2 новых; регрессий нет) |
| `.venv/bin/python -m pytest -q` (полный) | **355 passed, 2 skipped, 28 subtests** (база: 353+2 → +2; регрессий нет) |
| Репро-сценарий F-01 (50×10 через find_text_pairs) | crash устранён — покрыт новым end-to-end тестом |
| Тест тай-брейков при PYTHONHASHSEED=0/12345/999 | стабилен (F-03) |

Единственный warning — сторонний DeprecationWarning (starlette/anyio), существовал
до изменений. Линтеры/форматтеры в проекте не настроены (по отчётам t01–t04).

## Статусы находок

| id | статус |
|---|---|
| F-01 (blocker) | исправлено + 2 регрессионных теста (оба падали до фикса) |
| F-02 (minor) | задокументировано как отклонение (docstring pairs.py); решение за владельцем спеки |
| F-03 (minor) | исправлено (тотальный ключ порядка) |
| F-04 (minor) | исправлено (строгая проверка порядка) |

docs/CODEMAP.md, docs/CONTRACTS.md, docs/PROGRESS.md, docs/BASELINE.md в проекте
отсутствуют (подтверждено списком docs/) — документация артефактов ведётся в
sdlc-runs отчётах, как в итерации 1.