# QA-ревью спецификации, итерация 2 (spec-review-2)

```json
{
  "seriousProblems": false,
  "score": 91,
  "summary": "spec-v2.md устраняет оба BLOCKER предыдущего ревью: метрики anchor_positions (2321/1995/326) и verification_windows (449/172/277) разделены и сверены с эталоном; инвариант offset_samples ослаблен для 4 слабых записей с clock_drift (значения 6794061, -1186700, 2003490, 1231934 подтверждены как не кратные 512). Фактическое правило align() и ожидания для media-18/media-19 (reason=insufficient_evidence при нулевом confidence и первом related match) описаны верно и подтверждены кодом и данными. Диагностические изменения согласованы с обновлённым brief.md п.4, вынесены в раздел «Видимые пользователю изменения (к утверждению)» и не меняют принятые результаты. Числа 407/25, 2321/326, 449/277, 18/6/2 и тайминги 276.406/47.110/229.286 совпадают с results/e2_parallel_filetmp/sync_map.json. Реализуемость в candidates/tasks/confidence/engine/alignment_graph, детерминизм агрегации, кэш и совместимость JSON-схемы подтверждены чтением кода и схемы. Остались только несущественные формулировочные несогласованности в AC-05, R-012 и R-014, не требующие решения до реализации.",
  "problems": [
    "MINOR. spec-v2.md:366 (AC-05): для 4 записей с clock_drift формулировка «поля кандидата в evidence совпадают» неточна — по R-004 (spec-v2.md:177-179), 1.4 (spec-v2.md:109) и 5.1 (spec-v2.md:467,470-471) evidence.offset_samples у них меняется на голосованный и НЕ совпадает с эталонным (в эталоне он уточнён refine). R-006 (spec-v2.md:207-214) корректно исключает offset_samples из списка сверяемых полей кандидата; в AC-05 это исключение не повторено. Стоит написать «поля кандидата в evidence, кроме offset_samples».",
    "MINOR. spec-v2.md:301-304 (R-012 п.2): «статическая проверка отсутствия дублирующего литерала» сформулирована без ограничения; в пакете matching есть легитимные литералы 8 (fingerprints.py:15 fanout=8, а также 2048 и т.п.). AC-01 (spec-v2.md:362) уточняет «для этих условий», в R-012 уточнения нет; проверку нужно ограничить условиями support<8.",
    "MINOR. spec-v2.md:341-345 (R-014): в списке «не менять» указана «схема sync_map (кроме описанных полей)», хотя по R-010/5.4 правка схемы не требуется и не описана: matches — items типа object без обязательных полей, statistics в схеме не ограничен (schemas/sync_map.json, проверено). Формулировку стоит согласовать с R-010, чтобы разработчик не искал несуществующее изменение схемы.",
    "MINOR. spec-v2.md:111-113 (1.4) и 520-523 (5.5): для 4 изменяющихся сдвигов указаны только «голосованный, кратен 512» без новых числовых значений; пользователь при утверждении видит старые значения и правило замены, но не итоговые числа. Вычисление новых значений требует прогона candidates() (в эталоне они не сохранены), поэтому это приемлемо, но в отчёте о замере/утверждении стоит привести фактические 4 значения."
  ]
}
```

## Что проверено и чем подтверждено

### 1. Предыдущие BLOCKER'ы

1. **Метрики.** По `results/e2_parallel_filetmp/sync_map.json` пересчитано:
   - `matches`: 432; `evidence.support < 8`: 407 (`weak_local_verification` 403, `clock_drift_or_inconsistent_offset` 4); `support >= 8`: 25 (18 `verified`/accepted, 7 `weak_local_verification`, все 7 с `support=8`).
   - Сумма `len(anchor_positions)`: всего 2321, у слабых 1995, у сильных 326.
   - Сумма `evidence.verification_windows`: всего 449, у слабых 172 (159 у 403 weak_local_verification + 13 у 4 дрожащих), у сильных 277.
   - В spec-v2.md (1.2, R-006, AC-05, AC-11, 5.5) эти метрики разведены и подписаны; цели 326 и 277 достижимы и согласованы с планом замеров.
2. **offset_samples.** 403 слабых с `reason=weak_local_verification` не имеют `evidence.offset_samples` от `refine` (refinement.py:65-67 возвращает без него), поэтому их top-level сдвиг равен кандидатскому (tasks.py:79); все 403 кратны 512. 4 записи `clock_drift_or_inconsistent_offset` имеют уточнённый `refine` сдвиг: `media-8→media-0=6794061` (mod 512=333), `media-9→media-4=-1186700` (mod 512=116), `media-15→media-3=2003490` (mod 512=34), `media-18→media-4=1231934` (mod 512=62). Все пары этих 4 записей состоят только из слабых modes (support 4-7), поэтому refine для них не будет вызван и сдвиг станет голосованным (кратен 512) — он неизбежно отличается от эталонного. R-004/R-006/AC-05/1.4/5.5 теперь явно это разрешают; бриф п.4 разрешает смену диагностического `offset_samples` «без уточнения».

### 2. Правило unmatched и media-18/media-19

- Код: `alignment_graph.py:42-44` — для медиа без принятых рёбер `related = [m for m in matches if identity in (a_id,b_id)]`, `strongest = max(related, key=confidence, default=None)`, `reason = item.get("error") or strongest["reason"] ...`. При равных `confidence` Python `max()` возвращает первый элемент в порядке `matches`.
- Порядок `matches`: `engine.py:160-167` собирает записи в порядке stream_id, внутри — порядок `candidates()` (внутри пары modes идут в порядке убывания support, candidates.py:41-49). Значит порядок стабилен.
- Данные: первая связанная запись `media-18` — `media-18→media-0` (support=6, пропущена), далее в этом же порядке идут ещё две записи той же пары (support 5 и 6) и остальные; у `media-19` первая — `media-19→media-0` (support=6). У `media-18` есть проверяемый кандидат `media-18→media-7` (support=8, `weak_local_verification`, confidence=0.0); у `media-19` кандидатов с support>=8 нет. Все связанные записи обоих медиа имеют confidence=0.0 (проверено).
- Вывод в spec-v2 (R-007, AC-06, 1.4, 5.5) соответствует коду и данным: ожидание `reason="insufficient_evidence"` для обоих, условие «все связанные кандидаты пропущены» не используется, оговорён случай media-18. Порядок matches фиксируется R-004/R-009, `align()` не меняется (R-014). Верно.

### 3. Видимые пользователю диагностические изменения

- Раздел 1.4 titled «(к утверждению)» перечисляет: 407 записей matches (403/4), смену reason, смену offset у 4, удаление полей проверки/score_components, добавление verified/reason/verification_skipped; unmatched reason у media-18/19; новый ключ статистики; документацию. R-004/R-007/R-011/AC-06/AC-09 повторяют это требование.
- Соответствует brief.md п.4: сохраняются состав/порядок/media_id/file_path/confidence unmatched, допустимые изменения диагностики явно показаны пользователю. A-02/A-07 в spec-v2 и questions-v2 фиксируют трактовку.

### 4. Внутренняя согласованность и реализуемость

- R-001/R-002: отсев после итогового `candidate["support"]`; единая константа в пакете matching и использование в `confidence.py:22` (сейчас там литерал 8) и в новом коде `tasks.py` — реализуемо, `tasks.py` уже импортирует `confidence`; новых Config/CLI нет (соответствует Q-04).
- R-003: `candidates()` не меняется; `alternative_support` считается по всем modes в candidates.py:66-67 до любого отсева, порядок modes сохраняется — реализуемо.
- R-004/R-005: в `match_reference()` (tasks.py:67-83) цикл по hypotheses; для слабого кандидата можно не вызывать `refine`, собрать record с `offset_samples=candidate["offset_samples"]`, `evidence={**candidate, verified:False, reason:"insufficient_evidence", verification_skipped:True}`; `confidence()` при `verified=False` вернёт 0.0 и reason (confidence.py:6-7). Возврат счётчика пропусков на stream и суммирование в `engine.py` — реализуемо; результаты уже собираются по stream_id (engine.py:160-171), порядок сохраняется.
- R-009/R-010: счётчик агрегируется в родителе, общих изменяемых счётчиков между процессами нет; кэш затрагивает только fingerprinting (engine.py:79-135), отсев после `candidates()`; `schema_version` и ключи кэша не меняются — согласовано.
- Схема: `schemas/sync_map.json` — `matches.items` = `{"type":"object"}` без required, `statistics` не описан, `additionalProperties` не запрещён; удаление/добавление полей записей и ключа статистики валидацию не ломает. `unmatched_clips` требует media_id/file_path/confidence/reason — все остаются.
- R-008/R-012: краевые случаи (пустые anchors — support остаётся от первичного голосования, candidates.py:60-67; support>=8 при малом span/overlap — confidence.py:22-23; отмена `cancel.check()` в цикле tasks.py:69-70; workers=1/2; кэш) покрыты планом тестов. Существующие тесты (test_matching.py, test_fingerprint_cache.py, test_contracts.py) не завязаны на число/набор полей записей matches; ослабление не требуется.
- Ограничения области (R-014) согласуются с brief.md «Вне рамок»: кандидаты, refinement.py, align, схема, Config/CLI не меняются (кроме выноса константы).
- Тайминги: `matching_seconds=276.4055299869997`, `fingerprinting_seconds=47.11007601500023`, `verification_seconds=229.28612057200007` в эталоне; `verification_seconds` в engine.py:136-172 действительно покрывает `candidates()`+`refine()`+воркеры, поэтому объяснение «доля сокращения заранее не выводится из 449→277» корректно. Конфиг эталона (workers=8, cache off, fps=25, min_overlap=1, confidence_threshold=70, sample_rate=22050) совпадает с 1.2.
- Контрольные данные для замера существуют: 20 WAV `results/t11/e2/e2-src-*.wav` на месте, манифест на 20 источников/22050 Гц. Повторный прогон реализуем (в эталоне command.log есть успешный запуск).

### 5. Документация (R-011/AC-09)

Проверены текущие формулировки, которые R-011 требует исправить:
- `docs/matching.md:21` — «every candidate still goes through the unchanged local verification» (есть, нужно менять);
- `docs/matching.md:49` — «records evaluated candidates and their evidence in matches, including rejected candidates» (есть);
- `docs/development.md:48` и `docs/validation-report.md:27` — старые числа 432/276.406/18/6/2 без пометки «до» (есть, R-011 их упоминает);
- `docs/json-contracts.md:37` — описание evidence как безусловно содержащего local verification windows и score components (есть, нужно условное описание) и `:39` «Detailed evidence keys remain extensible; consumers should tolerate additive keys» (нужно дополнить неаддитивным изменением).
Требования R-011 покрывают эти места.

## Что не проверялось

- Реализация ещё не написана: фактический прогон после патча не выполнялся, регрессия и падение/прохождение новых тестов не проверялись (в этом режиме проверяется спецификация).
- Полный `pytest` на этапе ревью спеки не запускался; проверены только статическая совместимость существующих тестов и наличие маркера `ffmpeg`.
- Точные новые (голосованные) значения сдвигов для 4 записей не вычислялись: для этого нужен прогон `candidates()` на индексе. Установлено только, что они кратны 512 и поэтому отличаются от эталонных (эталонные не кратны 512).
- Чтение кода ограничено необходимым для проверки реализуемости: `matching/{candidates,tasks,confidence,refinement,alignment_graph,engine}.py`, `schemas/sync_map.json`, фрагменты docs и тестов.
