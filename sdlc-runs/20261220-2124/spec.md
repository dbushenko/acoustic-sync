# Спецификация: отсечение слабых кандидатов до локальной FFT-проверки

Статус: этап 1 (спецификация). Источник: `brief.md`.
Область: модуль `acoustic_sync.matching`, диагностика `sync_map`, документация, тесты и замеры.
Код на этом этапе не меняется.

## 1. Цель и контекст

### 1.1 Текущее поведение и проблема

1. `matching/candidates.py::candidates()` для каждой пары потоков (`q.stream`, `p.stream < q.stream`) голосует по хэшам, отбирает до трёх modes сдвига (`support >= 4`), затем пересчитывает `support` как число различных anchor-позиций в пределах ±2 бинов (`2 * bucket`) и сохраняет `support`, `span_seconds`, `anchor_first/last`, `anchor_positions` (до 15 позиций).
2. После пересчёта для каждого mode считается `alternative_support` = максимум `support` остальных modes той же пары (или 0).
3. `matching/tasks.py::match_reference()` вызывает `refinement.refine()` (локальную FFT-корреляцию по WAV-окнам) для **каждого** кандидата, включая кандидатов с `support` 4–7.
4. `matching/confidence.py::confidence()` при `support < 8` всегда возвращает `min(score, 49), "insufficient_evidence"`, а `match_reference()` принимает совпадение только при `reason == "verified"`. Поэтому кандидат с `support < 8` не может быть принят ни при каком `confidence_threshold` (включая 0): локальная проверка для него заведомо бесполезна для результата.
5. На сохранённом контрольном прогоне (`results/e2_parallel_filetmp/sync_map.json`, 20 источников, 8 воркеров, кэш выключен): 432 записи в `matches`, у 407 из них `support` 4–7; на них приходится 1995 из 2321 локальных проверочных окон (~86%); принятых совпадений 18; `matching_seconds` 276.406 с, из них `fingerprinting_seconds` 47.110 с и `verification_seconds` 229.286 с.

Проблема: локальная FFT-проверка тратит основное время на кандидатов, которые всё равно будут отклонены жёстким гейтом `support < 8`. При этом слабые варианты должны продолжать влиять на `alternative_support` сильных кандидатов (компонента uniqueness), а принятые совпадения, сдвиги, группы и состав unmatched не должны измениться.

### 1.2 Цель и измеримый результат

Цель: не выполнять локальную FFT-проверку для кандидатов с `support < 8` после пересчёта, сохранив корректный `alternative_support` и все принятые результаты, и отразить сокращение работы в статистике, тестах, замерах и документации.

Измеримый результат на контрольном наборе (`results/t11/e2/manifest.json`, 20 WAV, `workers=8`, `--no-fingerprint-cache`, `fps=25`, `min_overlap=1.0`, `confidence_threshold=70`, `sample_rate=22050`):

| Показатель | До | После (цель) |
| --- | --- | --- |
| `statistics.skipped_low_support_candidates` | нет | 407 |
| Записей в `matches` | 432 | 432 (записи пропущенных сохраняются, см. Q-01) |
| Кандидатов, прошедших `refine()` | 432 | 25 |
| Сумма `evidence.verification_windows` | 2321 | 326 (−86%) |
| `verification_seconds` | 229.286 | сокращение ≥ 70% |
| `matching_seconds` | 276.406 | сокращение ≥ 50% |
| Принятых совпадений / групп / unmatched | 18 / 6 / 2 | 18 / 6 / 2 без изменений |

Структурные показатели (407, 25, 326, 18/6/2) обязательны и детерминированы. Временные показатели замеряются до/после на одной машине и фиксируются фактическими числами в `docs/development.md` (см. R-013); недостижение временной цели не скрывается, а объясняется.

### 1.3 Границы

Входит:
- отсев кандидатов с итоговым `support < 8` перед локальной FFT-проверкой;
- единый источник значения порога 8 для отсева и `confidence()`;
- сохранение `alternative_support`, набора modes и порядка кандидатов;
- диагностическая запись пропущенных кандидатов в `matches`, новая статистика;
- тесты, замеры до/после, обновление документации.

Не входит (см. также раздел 8): временные окна по метаданным/именам, эпохи и сбросы часов, калибровка по якорям, изменение формата отпечатков/кэша/порогов принятия, снижение числа проверочных окон для сильных кандидатов, число modes и первичный порог `support >= 4`, изменение порядка секций таймлайна, экспорт, веб-интерфейс.

## 2. Глоссарий

| Термин | Значение |
| --- | --- |
| Кандидат (mode, гипотеза) | Объект, возвращаемый `candidates()` для пары потоков: `a_stream`, `b_stream`, `offset_samples`, `support`, `span_seconds`, `anchor_first`, `anchor_last`, `anchor_positions`, `alternative_support`. До трёх на пару. |
| `support` после пересчёта | Поле `support` кандидата после второго запроса в `candidates()` — число различных anchor-позиций в пределах ±2 бинов от `offset_samples`. Именно это значение использует `confidence()` и должен использовать отсев. |
| Слабый кандидат | Кандидат с `support < 8` после пересчёта. |
| Локальная FFT-проверка (`refine`) | `refinement.refine()`: чтение WAV-окон, FFT-корреляция, оценка сдвига/дрейфа. |
| `alternative_support` | Максимум `support` остальных modes той же пары потоков (0, если других modes нет). Входит в компоненту uniqueness оценки. |
| `verification_skipped` | Новый диагностический булев признак в `evidence` записи пропущенного кандидата (`true`). |
| `skipped_low_support_candidates` | Новая статистика: общее число кандидатов, не переданных в локальную проверку из-за `support < 8`. |
| Контрольный набор | Сохранённые 20 WAV `results/t11/e2/e2-src-*.wav`, манифест `results/t11/e2/manifest.json` и эталонный результат `results/e2_parallel_filetmp/sync_map.json`. |
| Пропущенный кандидат | Кандидат, для которого сработал отсев R-001 (запись в `matches` создаётся, `refine()` не вызывается). |

## 3. Требования

### Функциональные

**R-001. Отсев до локальной проверки.**
Кандидат, у которого `support` после пересчёта строго меньше 8, не передаётся в `refine()`: для него не выполняется локальная FFT-корреляция и не читаются WAV-окна проверки. Кандидат с `support >= 8` проходит проверку ровно как сейчас. Правило применяется к каждому кандидату независимо от `span_seconds`, `min_overlap`, `sample_rate`, `confidence_threshold` и числа воркеров.

**R-002. Единый источник порога.**
Значение 8 определено один раз как именованная константа уровня модуля в пакете `matching`. И предпроверочный отсев (R-001), и проверка `support < 8 -> insufficient_evidence` в `confidence()` используют одну и ту же константу; второго литерала `8` для этих двух проверок в коде быть не должно. При изменении константы обе границы меняются согласованно (7/8 при 8). Новых полей `Config`, CLI-опций и переменных окружения не вводится; порог не зависит от `confidence_threshold` и `min_overlap`.

**R-003. Сохранение `alternative_support` и набора modes.**
`alternative_support` вычисляется по всем modes пары (`a_stream`, `b_stream`), включая слабые, по текущему правилу и до/независимо от отсева. Не допускается отбрасывать слабые modes до выбора трёх modes, до пересчёта `support` или до расчёта `alternative_support`; первичный запрос (`support >= 4`), выбор до трёх modes, пересчёт `support`, `span_seconds`, `anchor_*` и `anchor_positions` не меняются. В `evidence` каждого кандидата (включая пропущенных) `alternative_support` совпадает с текущим. Компонента uniqueness и итоговый `confidence` проверяемых кандидатов не меняются.

**R-004. Диагностическая запись кандидата.**
`matches` содержит по одной записи на каждого кандидата, возвращённого `candidates()`, в прежнем порядке (выборка и порядок не меняются). Для пропущенного кандидата:
- top-level: `accepted=false`, `confidence=0.0`, `reason="insufficient_evidence"`, `offset_samples` = `candidate["offset_samples"]` (без уточнения), `offset_seconds = offset_samples / sample_rate`; остальные top-level поля (`a_id`, `b_id`, `a_stream`, `b_stream`) как сейчас;
- `evidence`: все поля кандидата (`a_stream`, `b_stream`, `offset_samples`, `support`, `span_seconds`, `anchor_first`, `anchor_last`, `anchor_positions`, `alternative_support`) плюс `verified=false`, `reason="insufficient_evidence"`, `verification_skipped=true`;
- в `evidence` отсутствуют поля локальной проверки (`overlap_seconds`, `overlap_start_samples`, `overlap_end_samples`, `verification_windows`, `correlation`, `offset_spread_seconds`, `uncertainty_seconds`, `verification_coverage`, `drift_ppm`, `window_offsets_samples`, `raw_window_offsets_samples`) и `score_components`.

Для непропущенных кандидатов состав и значения полей записи и `evidence` не меняются; `verification_skipped` им не добавляется.

**R-005. Статистика пропусков.**
В `statistics` верхнего уровня `sync_map` добавляется целочисленный ключ `skipped_low_support_candidates` (>= 0): общее по всем reference streams число кандидатов, для которых локальная проверка не запускалась по R-001. Ключ присутствует всегда, в том числе 0 при отсутствии пропусков. Счётчик считается по факту пропуска/признаку `verification_skipped`, а не по `reason == "insufficient_evidence"` (этот `reason` возможен и у проверенных кандидатов при малом span/overlap). Значение не зависит от `workers`, кэша и порядка завершения задач. Существующие ключи `statistics` сохраняют имена и смысл; счётчик `hypotheses` в логе по-прежнему равен общему числу кандидатов, включая пропущенных.

**R-006. Инварианты результатов на контрольных данных.**
На контрольном наборе при настройках из 1.2:
- для всех 432 записей `a_id`, `b_id`, `a_stream`, `b_stream`, `offset_samples`, `offset_seconds`, `confidence`, `accepted` совпадают с эталоном;
- все 18 принятых записей полностью совпадают с эталоном по `reason` и `evidence` (включая `score_components`) и `confidence`;
- все 25 непропущенных записей совпадают с эталоном по `reason` и `evidence`;
- `groups` (id, reference_id, состав, `offset_samples`, `confidence`, `relative_timing_known`), `aligned_clips`, `master_tracks` полностью совпадают;
- `unmatched_clips` сохраняют число, порядок, `media_id`, `file_path`, `confidence`.

**R-007. Диагностическое изменение `unmatched_clips`.**
Единственное допустимое изменение `unmatched_clips` — поле `reason` у медиа, все связанные кандидаты которых пропущены: на контрольном наборе `media-18` и `media-19` получают `reason="insufficient_evidence"` вместо `weak_local_verification`. Состав unmatched (какие медиа не попали в группы), их порядок, `media_id`, `file_path` и `confidence` не меняются. Изменение отражается в документации.

**R-008. Краевые случаи.**
- Пара, где все кандидаты слабые: ни один не передаётся в `refine()`; в `matches` только пропущенные записи; ошибок нет; пара не порождает принятых совпадений; счётчик учитывает всех.
- Пара со смесью сильных и слабых кандидатов: сильные проверяются и оцениваются как раньше; `alternative_support` сильных учитывает слабые; слабые пропускаются.
- `confidence_threshold = 0`: слабые кандидаты всё равно пропускаются и не принимаются (`accepted=false`, `reason="insufficient_evidence"`).
- Изменение `min_overlap` не влияет на отсев. Проверенный кандидат с `support >= 8`, но малым span или overlap по-прежнему получает `insufficient_evidence` через `confidence()` и содержит полные поля проверки.
- Правило одинаково для 11025 и 22050 Гц.
- Если пересчёт не вернул якорей (`anchors` пуст) и `support` остался от первичного голосования, отсев использует это итоговое значение `candidate["support"]`.
- Пропуск не выполняет файловых операций с WAV-ссылками и не должен создавать новых ошибок I/O; проверка отмены (`cancel.check()`) между кандидатами сохраняется.

**R-009. Детерминизм и многопроцессность.**
`matches` (состав, порядок, значения), `skipped_low_support_candidates`, `groups`, `unmatched_clips` одинаковы при `workers=1` и `workers>1` и не зависят от порядка завершения воркеров. Счётчик пропусков агрегируется в родителе из результатов потоков в порядке `stream_id`; общих изменяемых счётчиков между процессами нет.

**R-010. Кэш и совместимость.**
Формат и ключи fingerprint-кэша не меняются. Холодный и тёплый кэш дают одинаковые `matches`, счётчик пропусков, `groups`, `unmatched_clips` (различаются только статистика кэша и тайминги). Попадание в кэш не обходит отсев и не меняет `alternative_support`. `schema_version` остаётся `"1.0"`; изменения только аддитивные (новый ключ `statistics`, поля `evidence` пропущенных записей). Экспорт и веб-интерфейс не используют `matches` для сдвигов/групп и изменений не требуют; метрика `accepted_matches` на контроле остаётся 18.

**R-011. Документация.**
Обновить как минимум:
- `docs/matching.md`: описание отсева после пересчёта `support` (шаг candidate search/local FFT verification); единый порог с гейтом уверенности; формулировку в разделе про кэш «every candidate still goes through the unchanged local verification» заменить на «каждый кандидат с `support >= 8`…, слабые пропускаются»; раздел confidence/diagnostics — что `matches` содержит записи и пропущенных кандидатов с `verification_skipped=true`, `reason="insufficient_evidence"` и без полей проверки; перечень статистики;
- `docs/development.md`: результаты замера до/после на контрольном наборе (см. R-013), при упоминании числа тестов — актуальное число после добавления тестов;
- `docs/usage.md`: перечень полей `statistics` (включая `skipped_low_support_candidates`) и пояснение к диагностике пропусков в разделе просмотра результатов;
- `docs/json-contracts.md`: поля записи `matches` для пропущенного кандидата (`reason`, `verification_skipped`, отсутствие полей проверки) и новый ключ `statistics`;
- устранить в `docs/` (включая `validation-report.md`, если там повторяются старые числа/утверждения) противоречия: не должно оставаться утверждений, что локальную проверку проходит каждый кандидат, что в `matches` только проверенные кандидаты, или старых чисел контрольного прогона без пометки «до».

**R-012. Тесты.**
Добавить автоматические тесты (без FFmpeg и сети), покрывающие минимум:
1. границу 7/8: при `support=7` `refine()` не вызывается, при `support=8` вызывается; проверка через подмену/счётчик вызовов `refine`;
2. единый источник порога: отсев и `confidence()` используют одну константу (проверка границы и, если реализуемо, изменение константы согласованно меняет обе границы; статическая проверка отсутствия дублирующего литерала);
3. `alternative_support`: сильный кандидат сохраняет `alternative_support`, учитывающий слабый mode; компонента uniqueness и `confidence` не изменились;
4. форму записи пропущенного кандидата (R-004) и отсутствие полей проверки/`score_components`; запись проходит валидацию `sync_map`;
5. статистику: `skipped_low_support_candidates` равен числу пропущенных записей, равен 0 без слабых кандидатов, не зависит от `workers`; проверенные кандидаты с `reason="insufficient_evidence"` из-за span/overlap в счётчик не попадают;
6. инварианты на синтетическом наборе с сильными и слабыми кандидатами: принятые совпадения, сдвиги, группы, unmatched не меняются по сравнению с ожидаемым эталоном; `workers=1` и `workers=2` дают одинаковый результат;
7. отсутствие регрессии при `confidence_threshold=0` и разных `min_overlap`/`sample_rate`.

Существующие тесты не ослаблять. Полный прогон `python -m pytest -m 'not ffmpeg'` должен быть зелёным. Как минимум один новый тест должен падать на исходной ревизии (до изменения) и проходить после.

**R-013. Замер до/после.**
Выполнить замер на контрольном наборе до и после изменения в одинаковом окружении (ОС, CPU, Python, NumPy, SciPy, дата/время), с `workers=8`, `--no-fingerprint-cache`, `fps=25`, выходом в отдельный файл (например, `results/skip_weak_before.json` / `results/skip_weak_after.json`). Достаточно: до — эталон `results/e2_parallel_filetmp/sync_map.json` (и/или повторный прогон исходной ревизии), после — прогон изменённой ревизии; команда и окружение фиксируются. Зафиксировать в `docs/development.md`: команду, окружение, `matching_seconds`, `fingerprinting_seconds`, `verification_seconds`, `skipped_low_support_candidates`, `fingerprints`, `accepted_matches`, число записей `matches`, суммы `verification_windows`, число групп/unmatched. Проверить инварианты R-006/R-007 сравнением с эталоном (скриптом или разовым сравнением с сохранённым результатом). Дополнительно допускается прогон `python -m tests.performance.benchmark` (100 файлов) для контроля отсутствия регрессии.

**R-014. Сохранение области.**
Не менять: алгоритм кандидатов (бины, порог 4, до 24 бинов, до 3 modes, ±2 бина пересчёта, до 15 anchor-позиций), `refinement.py` (окна, радиус, корреляции, гейты), веса/пороги `confidence()` кроме вынесения константы, `alignment_graph.py`, формат fingerprint/кэша, `Config`/CLI, схему `sync_map` (кроме аддитивных полей), экспорт, веб-интерфейс, порядок секций таймлайна.

### Нефункциональные

- Производительность: на контрольном наборе число вызовов `refine()` не превышает 25 (было 432), сумма `verification_windows` — 326 (было 2321); временные цели из 1.2.
- Надёжность: результаты детерминированы, отмена и ошибки обрабатываются как сейчас; отсутствие новых файловых операций в пути пропуска.
- Совместимость: аддитивные изменения JSON; потребители, допускающие расширяемые поля `evidence`/`statistics`, не ломаются.

## 4. Критерии приёмки

| ID | Требования | Проверяемое утверждение |
| --- | --- | --- |
| AC-01 | R-001, R-002 | Тест с подменой `refine`: кандидат с `support=7` не вызывает `refine`, с `support=8` — вызывает. В коде одна именованная константа порога; обе проверки используют её; поиск по `matching/` не находит второго литерала 8 для этих условий. |
| AC-02 | R-003 | На контрольном прогоне `evidence.alternative_support` всех 432 записей равен эталонному; `score_components.uniqueness` и `confidence` 25 непропущенных записей совпадают с эталоном. |
| AC-03 | R-004 | Для всех 407 пропущенных записей: `accepted=false`, `confidence=0.0`, `reason="insufficient_evidence"`, `evidence.verification_skipped=true`, есть поля кандидата, отсутствуют поля проверки и `score_components`; для 25 непропущенных записей поля/значения не изменены. `validate(sync, "sync_map")` проходит. |
| AC-04 | R-005 | `statistics.skipped_low_support_candidates == 407` на контроле; равно числу записей с `verification_skipped=true`; равно 0 в тесте без слабых кандидатов; одинаково при `workers=1` и `workers=2`; проверенные кандидаты с `reason="insufficient_evidence"` (span/overlap) не учитываются. |
| AC-05 | R-006 | Сравнение после/эталон: 432 записи совпадают по `(a_id,b_id,a_stream,b_stream,offset_samples,offset_seconds,confidence,accepted)`; 18 принятых и 25 непропущенных совпадают по `reason`/`evidence`; `groups`, `aligned_clips`, `master_tracks` идентичны; `unmatched_clips` идентичны по составу, порядку, `media_id`, `file_path`, `confidence`. |
| AC-06 | R-007 | У `media-18` и `media-19` в `unmatched_clips` `reason="insufficient_evidence"`; остальные поля и прочие элементы списка без изменений; изменение описано в `docs/usage.md`/`docs/matching.md`. |
| AC-07 | R-008 | Автотесты: пара только со слабыми кандидатами (все пропущены, `refine` не вызван); `confidence_threshold=0` (слабые не приняты); `min_overlap` не влияет на отсев; 11025 и 22050; проверенный кандидат с малым span/overlap сохраняет `insufficient_evidence` с полями проверки; пустой пересчёт использует итоговый `support`. |
| AC-08 | R-009, R-010 | Автотесты: `workers=1` vs `workers=2` идентичны по `matches`/счётчику/группам/unmatched; холодный и тёплый кэш дают одинаковые результаты и счётчик; `schema_version == "1.0"`; `validation` и веб-метрика `accepted_matches=18` на контроле. |
| AC-09 | R-011 | В `docs/matching.md`, `docs/development.md`, `docs/usage.md`, `docs/json-contracts.md` описаны отсев, `verification_skipped`, `reason`, новый ключ статистики и замеры; в `docs/` нет утверждений, что каждый кандидат проходит локальную проверку, и устаревших чисел без пометки «до». |
| AC-10 | R-012 | `python -m pytest -m 'not ffmpeg'` зелёный; новые тесты из R-012 присутствуют; хотя бы один новый тест падает на исходной ревизии. |
| AC-11 | R-013 | В `docs/development.md` записаны команда, окружение, показатели до/после; фактические значения: пропущено 407, проверено 25, окон 326, принято 18, группы 6, unmatched 2; временные цели достигнуты или отклонение объяснено. |
| AC-12 | R-014 | Дифф не затрагивает запрещённые из R-014 модули/поведение; набор modes, `candidate`-поля и порядок записей не изменены. |

### 4.2 План тестов

1. Модульные тесты (новые или в `tests/unit/test_matching.py` / отдельном файле `tests/unit/test_weak_candidates.py`):
   - инструментированный `match_reference()` с подменой `candidates`/`refine`: границы 7/8, отсутствие вызова `refine` для слабых, форма записей, счётчик пропусков;
   - прямой тест `confidence()`: при `support=8` гейт не срабатывает по support (гейт может сработать по span/overlap), при `support=7` — `insufficient_evidence`; порог берётся из той же константы;
   - тест `candidates()` на синтетическом SQLite-индексе или синтетических данных: сильный и слабый modes одной пары, `alternative_support` сильного учитывает слабый, оба mode возвращаются в прежнем порядке;
   - тест движка на коротком синтетическом наборе: слабые кандидаты пропущены, сильные приняты/отклонены как ожидается, `statistics.skipped_low_support_candidates`, `workers=1` vs `2`;
   - тест `confidence_threshold=0` и `sample_rate=11025`;
   - проверка валидации `sync_map` с пропущенными записями.
2. Регрессионный прогон: `python -m pytest -m 'not ffmpeg'` (полный набор, включая существующие тесты `test_matching.py`, `test_fingerprint_cache.py`, `test_contracts.py`).
3. Разовый контрольный тест на сохранённом наборе (не в CI из-за длительности): прогон `acoustic-sync match --manifest results/t11/e2/manifest.json --sync_map <out> --workers 8 --no-fingerprint-cache --fps 25` и сравнение с эталоном по AC-05/AC-06 (скрипт сравнения можно оформить как `scripts/`-утилиту или разовый Python-скрипт; в поставку библиотеки не включать без необходимости).
4. Замер 100-файлового бенчмарка (`python -m tests.performance.benchmark --workers 8`) — по желанию, для контроля регрессии короткого набора.

### 4.3 План замеров

1. До изменения: зафиксировать эталонные значения из `results/e2_parallel_filetmp/sync_map.json` и/или выполнить прогон текущей ревизии на контрольном манифесте в целевом окружении (выход в отдельный JSON вне защищённых входов).
2. После изменения: выполнить тот же прогон той же командой и в том же окружении, выход в отдельный JSON.
3. Сравнить: структурные инварианты (AC-05, AC-06), счётчики (407/25/326/18/6/2), тайминги; проверить, что `sum(evidence.verification_windows)` по непропущенным записям равна 326, а по пропущенным поля проверки отсутствуют.
4. Записать результаты в `docs/development.md` с окружением и датой; при расхождении таймингов с целью — объяснить (нагрузка, кэш ОС и т.п.), не подменяя структурные показатели.

## 5. Интерфейсы и данные

### 5.1 `matches[]`: запись пропущенного кандидата

Пример структуры (значения — иллюстрация из эталонной записи `media-18 -> media-0`, `support=6`):

```json
{
  "a_id": "media-18",
  "b_id": "media-0",
  "a_stream": 0,
  "b_stream": 0,
  "offset_samples": 12300288,
  "confidence": 0.0,
  "accepted": false,
  "reason": "insufficient_evidence",
  "evidence": {
    "a_stream": 18,
    "b_stream": 0,
    "offset_samples": 12300288,
    "support": 6,
    "span_seconds": 651.1513832199546,
    "anchor_first": 13127808,
    "anchor_last": 27043840,
    "anchor_positions": [12685952, 13127808, 15430144, 20402688, 27040896, 27043840],
    "alternative_support": 6,
    "verified": false,
    "reason": "insufficient_evidence",
    "verification_skipped": true
  },
  "offset_seconds": 557.8361904761905
}
```

Правила:
- `verification_skipped` присутствует только у пропущенных записей и равно `true`;
- у пропущенных записей нет ключей `overlap_seconds`, `overlap_start_samples`, `overlap_end_samples`, `verification_windows`, `correlation`, `offset_spread_seconds`, `uncertainty_seconds`, `verification_coverage`, `drift_ppm`, `window_offsets_samples`, `raw_window_offsets_samples`, `score_components`;
- `offset_samples` в `evidence` и на верхнем уровне — голосованный сдвиг кандидата;
- у непропущенных записей набор полей прежний, `verification_skipped` отсутствует.

### 5.2 `statistics`

| Ключ | Тип | Смысл |
| --- | --- | --- |
| `skipped_low_support_candidates` (новый) | integer, >= 0 | Число кандидатов, не переданных в локальную FFT-проверку из-за `support < 8` после пересчёта, суммарно по всем reference streams. Есть всегда. |

Остальные ключи (`fingerprints`, `reference_streams`, `matching_seconds`, `fingerprinting_seconds`, `verification_seconds`, `fingerprint_cache_hits`, `fingerprint_cache_misses`, `accepted_matches`) не меняют имя и смысл. `matching_seconds` остаётся общим временем стадии matching; `verification_seconds` — временем стадии проверки/оценки (должно заметно сократиться).

### 5.3 Кандидаты и потоки

- `candidates()` по-прежнему возвращает все modes (до 3 на пару) с полями и порядком как сейчас; отсев не меняет её контракт.
- `match_reference()` возвращает результат потока с записями `matches` и числом пропусков (внутреннее поле для агрегации; имена внутренних полей — на усмотрение разработчика, важно, чтобы родитель мог детерминированно сложить счётчик).
- Родитель (`engine.match`) суммирует пропуски и пишет `statistics.skipped_low_support_candidates`; порядок записей в `matches` — по `stream_id` и порядку кандидатов, как сейчас.
- Лог: строка на запись по-прежнему выводится движком; пропущенные записи видны с `confidence=0.00` и `reason=insufficient_evidence`; число гипотез в логе не меняется (включает пропущенных).

### 5.4 Конфигурация и контракты

- `Config`, CLI, веб-форма: без новых параметров. Порог 8 — внутренняя константа `matching` (единый источник, см. R-002). `confidence_threshold` и `min_overlap` не влияют на отсев.
- `sync_map` JSON Schema: `schema_version` остаётся `"1.0"`; `matches` имеет расширяемую структуру, `statistics` не ограничен схемой — жёстких изменений схемы нет. Документация `docs/json-contracts.md` обновляется.
- Fingerprint-кэш: без изменений ключей/формата/версии.

### 5.5 Контрольные данные (для тестов и замеров)

- Манифест: `/home/dim/Work/acoustic/acoustic-sync/results/t11/e2/manifest.json`.
- Исходные WAV: `/home/dim/Work/acoustic/acoustic-sync/results/t11/e2/e2-src-000.wav` … `e2-src-019.wav` (20 файлов, ~820 с каждый, 22050 Гц mono; не изменять — проверяются размер и mtime из манифеста).
- Эталонный результат: `/home/dim/Work/acoustic/acoustic-sync/results/e2_parallel_filetmp/sync_map.json`, лог: `.../command.log`.
- Эталонные факты: 432 записи `matches`; 407 с `support` 4–7 (403 `weak_local_verification`, 4 `clock_drift_or_inconsistent_offset`), 25 с `support >= 8` (18 принятых `verified` и 7 отклонённых с `support=8`); 18 принятых, 6 групп, 2 unmatched (`media-18`, `media-19`); сумма `verification_windows` 2321 (1995 у слабых); статистика: `fingerprints=3345157`, `reference_streams=20`, `matching_seconds=276.4055299869997`, `fingerprinting_seconds=47.11007601500023`, `verification_seconds=229.28612057200007`, `fingerprint_cache_hits=0`, `fingerprint_cache_misses=20`, `accepted_matches=18`.

## 6. Допущения и открытые вопросы

Полный список с вариантами по умолчанию — в `questions.md`. Ключевые допущения, на которых построены критерии приёмки:

| ID | Допущение |
| --- | --- |
| A-01 | Записи пропущенных кандидатов сохраняются в `matches` с `verification_skipped=true` (Q-01). Если команда решит исключать их из `matches`, потребуется пересмотр AC-03/AC-04/AC-05/AC-06 и способа расчёта unmatched. |
| A-02 | «unmatched не должны измениться» трактуется как неизменность состава/порядка/`media_id`/`file_path`/`confidence`; изменение `reason` у `media-18`/`media-19` на `insufficient_evidence` — допустимое диагностическое изменение (Q-02). |
| A-03 | Имя статистики — `skipped_low_support_candidates`, счётчик общий по всем потокам (Q-03). |
| A-04 | Порог 8 не конфигурируется через `Config`/CLI; меняется только константой в коде (Q-04). |
| A-05 | Временные цели (≥70% для `verification_seconds`, ≥50% для `matching_seconds`) — ориентир для замера, а не CI-гейт; обязательны структурные показатели (Q-06). |
| A-06 | Для замера пригоден сохранённый манифест и WAV; при невозможности повторного «до» в том же окружении используется эталонная статистика 276.406 с с пометкой (Q-07). |
