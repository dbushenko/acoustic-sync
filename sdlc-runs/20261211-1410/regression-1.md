# Этап 5 (регрессия): complete mode для текстового матчинга

- Дата: 2026-12-11 (сессия 20261211-1410)
- Проверяющий: QA-агент (пресет qa)
- Проверялось: полный тест-набор, E-2 diag, zero-miss гарантия, scale day10/day20, документационная согласованность.
- Окружение: /home/dim/Work/acoustic/acoustic-sync, .venv/bin/python (Python 3.14), все проверки запущены из корня проекта.

## Таблица проверок

| № | Команда | Ожидание | Факт | Вердикт |
|---|---------|----------|------|---------|
| 1 | `.venv/bin/python -m pytest -q` | 432 passed, 2 skipped, 0 failures | `432 passed, 2 skipped, 1 warning, 28 subtests passed in 27.25s`, exit 0. Warning — DeprecationWarning starlette/anyio (внешняя зависимость, не регрессия). | pass |
| 2 | `.venv/bin/python scripts/diag_e2_mechanism.py` | 12/12 пар, lost_sources=[], sims=[1.0] | exit 0; во всех режимах (A default, D unlimited, E1 uncap postings, E2 disjoint vocab): `matched_expected=12/12 lost_sources=[] sims=[1.0]` | pass |
| 3 | `.venv/bin/python scripts/verify_no_misses.py` | exit 0, missing=0 на 0.3/0.5/0.8, «ZERO-MISS GUARANTEE: HOLDS» | exit 0; `threshold=0.3/0.5/0.8: expected=36 found=36 missing=0`; строка `ZERO-MISS GUARANTEE: HOLDS`. Заняла < 1 мин. | pass |
| 4 | `timeout 900 .venv/bin/python scripts/scale_textmatch.py day10 day20` | day10/day20 complete: missing=0 | exit 0; `day10 mode=complete ... expected_src_pairs=120 missing=0` (9.65s), `day20 mode=complete ... expected_src_pairs=240 missing=0` (22.23s matching, ~соответствует ожиданию брифа ~24s); bounded-режимы показывают missing>0 как и ожидалось (контраст complete vs bounded). | pass |
| 5 | Документация (только чтение) | docs/json-contracts.md (~стр. 71) описывает max_postings_per_ngram в reuse_key; matching.md/requirements.md упоминают complete mode | docs/json-contracts.md:69 и :71 перечисляют параметры (`max_pairs_per_source, ngram_size, candidate_limit`) — **max_postings_per_ngram отсутствует**. docs/matching.md и docs/requirements.md — **нет упоминаний complete mode / трёх параметров** (единственное совпадение «complete» в requirements.md:27 не относится). Код при этом корректен: дефолты None (pairs.py:106, artifact.py:143), `_PARAMETER_ORDER` расширен (artifact.py:106). | fail (minor) |

## Находки

| id | severity | место | описание |
|----|----------|-------|----------|
| D-1 | minor | docs/json-contracts.md:69,71 | Список параметров хэша reuse_key (и блок `parameters`, стр. 69) не содержит нового параметра `max_postings_per_ngram`. Ожидалось: параметр перечислен, т.к. он входит в хэш и инвалидирует старые артефакты stage-2. Исправляется этапом 6. |
| D-2 | minor | docs/matching.md, docs/requirements.md | Нет упоминания complete mode и трёх параметров с дефолтом None (гарантия zero-miss по тексту). Исправляется этапом 6. |
| O-1 | наблюдение | sdlc-runs/20261211-1410/ | solution.md ещё не создан (в каталоге только brief.md) — это продукт этапа 6, не дефект регрессии. |

## Итог

- Проверки 1–4 (функциональные критерии приёмки брифа): все pass. Zero-miss гарантия подтверждена независимо (verify_no_misses + scale day10/day20). Регрессий относительно ожиданий брифа нет: 432/2/0 как и в сессии разработки; производительность day20 (22.23s matching) в пределах ожиданий.
- Единственные проблемы — устаревшая документация (D-1, D-2), классифицирована как minor, на seriousProblems не влияет.

```json
{"seriousProblems": false, "score": 95, "summary": "Все функциональные критерии приёмки этапа 5 пройдены: pytest 432 passed/2 skipped/0 failures; E-2 12/12 пар, lost_sources=[], sims=[1.0]; verify_no_misses missing=0 на порогах 0.3/0.5/0.8, ZERO-MISS GUARANTEE: HOLDS; scale_textmatch day10/day20 complete missing=0. Регрессий нет. Найдено 2 minor: устаревшая документация (json-contracts.md не содержит max_postings_per_ngram в списке reuse_key; matching.md/requirements.md не описывают complete mode) — исправляется этапом 6.", "problems": [{"severity": "minor", "area": "docs/json-contracts.md", "description": "Списки параметров на стр. 69 и 71 (parameters, reuse_key) не включают новый параметр max_postings_per_ngram", "expected": "Параметр перечислен в описании хэша reuse_key, т.к. инвалидирует старые stage-2 артефакты", "actual": "Устаревший список: max_pairs_per_source, ngram_size, candidate_limit без max_postings_per_ngram"}, {"severity": "minor", "area": "docs/matching.md, docs/requirements.md", "description": "Нет упоминания complete mode и дефолтов None для трёх параметров текста-матчинга", "expected": "Документация описывает complete mode (zero-miss гарантия по тексту)", "actual": "Упоминания отсутствуют"}]}
```