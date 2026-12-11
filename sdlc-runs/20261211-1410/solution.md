# Решение инкремента: complete mode для текстового матчинга (ноль пропусков по тексту)

- Прогон: sdlc-runs/20261211-1410 (2026-12-11)
- Основание: [brief.md](brief.md); вердикт регрессии (этап 5): [regression-1.md](regression-1.md) — 432 passed / 2 skipped / 0 failures; E-2 12/12; ZERO-MISS GUARANTEE: HOLDS.
- Этап 6: документация решения (этот файл + актуализация docs/json-contracts.md, docs/matching.md, docs/requirements.md).

## Что реализовано

Инкремент закрывает требование пользователя из brief.md: «Пропуски по тексту для меня не допустимы» — то, что может быть синхронизировано, синхронизируется в первую очередь по тексту, быстро и без пропусков.

1. **Complete mode — дефолт везде.** Три параметра усечения `max_pairs_per_source`, `candidate_limit`, `max_postings_per_ngram` имеют дефолт `None` во всём стеке (`config.py`, `textmatch/pairs.py`, `textmatch/index.py`, `textmatch/artifact.py`, `schemas/text_matches.json`). При `None` нет ни одного слоя усечения: **любая пара окон с Dice ≥ min_similarity находится** — гарантия нулевых пропусков по тексту относительно заданного `min_similarity` в рамках одного прогона.
2. **Точный score reuse / дедуп запросов.** Каждая пара скорится ровно один раз: identical float сходимость достигается индексным наковлением overlap; для идентичных `(media_id, text)` работает query-cache (`textmatch/pairs.py`) — повторные одинаковые тексты не пересчитываются.
3. **Фикс фикстуры E-2.** `tests/fixtures/benchmark_e2.py`: инъекционное отображение слов (устранено неинъективное отображение, дававшее ложные кросс-групповые подобия 0.826) + guard `num_groups × 16 ≤ 576` слогов² в `_validate`. E-2 теперь 12/12 пар, `lost_sources=[]`, sims только `[1.0]`.
4. **Расширение `reuse_key`.** `_PARAMETER_ORDER` / хэш параметров дополнены `max_postings_per_ngram` (`textmatch/artifact.py`) — старые артефакты stage-2 честно инвалидируются и пересчитываются при смене параметров.
5. **Зонды производительности и гарантии.** `scripts/scale_textmatch.py` (сценарии day/day10/day20/week/month, complete и bounded режимы), `scripts/verify_no_misses.py` (brute-force проверка zero-miss на порогах 0.3/0.5/0.8), `scripts/diag_e2_mechanism.py` (механизм E-2 во всех режимах).

Итог регрессии (этап 5): все функциональные критерии приёмки брифа пройдены, serious-проблем не обнаружено (score 95).

## Структура проекта и ключевые файлы инкремента

| Файл | Назначение |
|---|---|
| `src/acoustic_sync/textmatch/index.py` | Инвертированный n-gram индекс (`NgramIndex`), генерация кандидатов и накопление overlap; при `candidate_limit=None`/`max_postings_per_ngram=None` — без усечения (complete mode). |
| `src/acoustic_sync/textmatch/pairs.py` | Граница пайплайна stage-2 (`find_text_pairs`): нормализованные окна → `TextPair`-пары; query-cache для идентичных `(media_id, text)`; капы применяются только при числовых значениях параметров. |
| `src/acoustic_sync/textmatch/similarity.py` | Метрика: char n-gram Dice similarity (`char_ngram_counts`, `metric_name`). |
| `src/acoustic_sync/textmatch/artifact.py` | Артефакт `text_matches`: `_PARAMETER_ORDER` (расширен `max_postings_per_ngram`), `reuse_key`, `stage2_run`, запись/загрузка. |
| `src/acoustic_sync/config.py` | `Config`: три параметра complete mode с дефолтом `None`, валидация «None либо integer». |
| `src/acoustic_sync/schemas/text_matches.json` | JSON-схема артефакта; блок `parameters` включает `max_postings_per_ngram`. |
| `tests/fixtures/benchmark_e2.py` | Фикстура E-2: инъекционное отображение слов + guard в `_validate`. |
| `scripts/scale_textmatch.py` | Зонд масштабирования: day10/day20 complete — missing=0, ~10–24 с, <400 МБ. |
| `scripts/verify_no_misses.py` | Brute-force проверка zero-miss гарантии на порогах 0.3/0.5/0.8. |
| `scripts/diag_e2_mechanism.py` | Диагностика механизма E-2 (режимы A/D/E1/E2). |

Документация, актуализированная этим этапом: `docs/json-contracts.md` (список параметров хэша `reuse_key`), `docs/matching.md` (раздел о complete mode), `docs/requirements.md` (требование нулевых пропусков по тексту, принято).

## Как установить, запустить и пользоваться

Установка (из корня проекта):

```bash
bash scripts/install.sh --profile web          # или --profile runtime|dev
```

CLI-прогон (текстовый этап включён по умолчанию):

```bash
.venv/bin/acoustic-sync run --input_dir <папка_с_медиа> --output_xml out.xml
# ключевые для текстового матчинга: --asr-mode faster-whisper (default), --min-similarity 0.8 (default)
```

Веб-интерфейс:

```bash
bash scripts/run-web.sh [порт: по умолчанию 8765] [--no-browser]
```

**Complete mode включён по умолчанию и не требует настройки.** Выключить его (вернуть усечение для сверхбольших корпусов) можно только через Python API — эти три параметра не выставлены в CLI/веб-форме:

```python
from acoustic_sync.config import Config
config = Config(max_pairs_per_source=50, candidate_limit=200, max_postings_per_ngram=100)
```

Оставив `None` (дефолт), complete mode сохраняется.

## Как запустить тесты и проверочные зонды

Из корня проекта, в окружении `.venv`:

```bash
.venv/bin/python -m pytest -q                     # ожидалось: 432 passed, 2 skipped, 0 failures
.venv/bin/python scripts/verify_no_misses.py      # ожидалось: missing=0 на порогах 0.3/0.5/0.8, «ZERO-MISS GUARANTEE: HOLDS»
.venv/bin/python scripts/scale_textmatch.py day10 day20
                                                  # ожидалось: mode=complete, missing=0 (day10 ~10 с, day20 ~22–24 с)
.venv/bin/python scripts/diag_e2_mechanism.py    # ожидалось: 12/12 пар, lost_sources=[], sims=[1.0] во всех режимах
```

Фактические результаты регрессии (regression-1.md): все четыре проверки — pass (432/2/0; missing=0; E-2 12/12; day10 9.65 с, day20 22.23 с matching).

## Известные ограничения

1. **Θ(N²) поведение complete mode при плотном дублирующемся контенте.** Это цена гарантии нуля пропусков по тексту. Для рабочего сценария (прогон по одному дню, ≤20 ч исходника) это 10–24 с и <400 МБ — в пределах ожиданий брифа. Сценарии week/month сознательно не используются в рабочем режиме; при необходимости усечение возвращается установкой числовых caps (см. выше).
2. **Гарантия относительна `min_similarity` и действует в рамках одного прогона.** Zero-miss означает: ни одна пара окон с Dice ≥ min_similarity не потеряна на этапе текста. Она не гарантирует нахождение пары, если текст не был транскрибирован, и не распространяется на акустический этап (там действуют confidence-гейты как прежде).
3. **При установке числовых caps усечение возвращается by design.** `max_pairs_per_source`/`candidate_limit`/`max_postings_per_ngram` снова начинают ограничивать поиск, и гарантия пропусков уже не действует.
4. **Старый артефакт stage-2 инвалидируется новым `reuse_key`** (добавлен `max_postings_per_ngram`) — пересчёт при первом запуске после обновления является корректным ожидаемым поведением.
5. Заблокированных подзадач нет; открытый список вопросов брифа пуст. Изменение контракта слияния (streaming/connected components) не согласовано и не реализовано.
