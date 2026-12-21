# QA-ревью спецификации, итерация 5 (spec-review-5)

```json
{
  "seriousProblems": false,
  "score": 94,
  "summary": "spec-v5.md устраняет MAJOR spec-review-4: R-014 и AC-12 явно разрешают в web/app.py allowlist settings.js и поле JobRequest.min_support со строгой валидацией 4–100000, а в web/jobs.py — сохранение/передачу/нормализацию min_support (submit/_run), не открывая других изменений. MINOR также закрыты: AC-05 про 403 без «кроме offset_samples», AC-16 разделяет Node-тест validateForm и связку #form-error/отсутствие POST, Node.js 18+ зафиксирован в docs/installation.md, статическая проверка JS ограничена контекстом min_support. Прежние числа и диагностические изменения подтверждены по эталону results/e2_parallel_filetmp/sync_map.json; реализуемость в текущем коде проверена, полный pytest -m 'not ffmpeg' зелёный (181 passed, 1 deselected, 28 subtests; Node v24.15.0, Python 3.14.4). Остаются только две мелкие несогласованности формулировок AC и объёма контрольных прогонов, не влияющие на реализацию.",
  "problems": [
    "MINOR. spec-v5.md:575-579 (R-013), 904-905 (4.4), 763 (AC-11) противоречат spec-v5.md:554-557 (R-012 п.13), 770 (AC-18) по обязательному набору контрольных прогонов с изменённым min_support: R-013/4.4/AC-11 требуют обязательно --min-support 9 и лишь «если позволяет время» 5/4, а 100000 — «при возможности»; R-012 п.13 и AC-18 требуют подтверждения всей таблицы 5.5 для 4, 5, 6, 7, 9, 100000. Нужно согласовать: либо все пороги обязательны, либо смягчить AC-18/AC-11; иначе разработчик, выполнивший ровно R-013, может не выполнить AC-18. На реализацию не влияет.",
    "MINOR. spec-v5.md:754 (AC-02): утверждение «score_components.uniqueness и confidence 25 непропущенных записей совпадают с эталоном» неточно — по эталону score_components есть только у 18 принятых записей, у 7 отклонённых weak_local_verification (support=8) его нет (это верно сказано в R-006:326-328 и AC-05:757). Также spec-v5.md:757 (AC-05) говорит про «offset_samples/offset_seconds (top-level и в evidence)» у 4 записей, хотя offset_seconds есть только у top-level записи (R-004, 5.1). Стоит поправить формулировки AC, чтобы тест не требовал отсутствующих полей."
  ]
}
```

## 1. Устранение замечаний spec-review-4

### MAJOR: R-014/AC-12 и web/app.py, web/jobs.py

Устранён. Проверено по spec-v5.md и исходникам:

- R-014 (spec-v5.md:587-611) разрешает в `web/app.py` ровно два изменения: добавление
  `settings.js` в allowlist статического маршрута и поля `min_support` в Pydantic-модель
  `JobRequest` со строгой валидацией 4–100000 и default из `DEFAULT_MIN_SUPPORT`; в
  `web/jobs.py` — сохранение/передачу `min_support` в job и команду CLI и нормализацию
  отсутствующего поля для `submit`/`_run`. Отдельно указано, что иных изменений этих файлов не
  требуется. AC-12 (spec-v5.md:764) повторяет эти же границы.
- В текущем коде это действительно минимальный и достаточный объём:
  - `JobRequest` находится в `src/acoustic_sync/web/app.py:31-40`; импорт `DEFAULT_WORKERS` из
    `acoustic_sync.config` там уже есть, `field_validator` (Pydantic v2) уже используется для
    `fps`, поэтому строгий валидатор `min_support` реализуем без других правок `app.py`.
  - `submit()` делает `data = values.model_dump()` (web/app.py:143) — новое поле попадёт в job
    автоматически; «другие изменения не требуются» корректно.
  - allowlist статики — `src/acoustic_sync/web/app.py:186-190` (`{"app.js", "style.css"}`),
    добавление `settings.js` однострочно; CSP остаётся `script-src 'self'`.
  - `JobManager.submit` — `src/acoustic_sync/web/jobs.py:104-122`, `_run` — `jobs.py:178-184`;
    сейчас `_run` собирает команду из `job["input_dir"]`, `job["fps"]`,
    `job["confidence_threshold"]`, `job["workers"]`. Добавление `--min-support` с
    `job.get("min_support", DEFAULT_MIN_SUPPORT)` и нормализация в `submit` укладываются в
    разрешённые правки и защищают `tests/unit/test_web.py::request_values` (строка 26) и старые
    `status.json` от `KeyError`.
- Открытия лишнего не видно: R-014 по-прежнему запрещает менять алгоритмы кандидатов/refine/
  align, схему, CSP (кроме allowlist), другие параметры UI/CLI, новые эндпоинты и npm-зависимости.

### MINOR: AC-05, AC-16, Node.js 18+ в installation.md, статическая проверка JS

- **AC-05** (spec-v5.md:757): «кроме offset_samples» у 403 убрано; исключение оставлено только
  для 4 записей с `clock_drift_or_inconsistent_offset`. Проверено по эталону: у 403 записей с
  `weak_local_verification` `offset_samples` = `evidence.offset_samples`, кратен 512; не кратны
  512 ровно 4 записи (`media-8→media-0` 6794061, `media-9→media-4` −1186700,
  `media-15→media-3` 2003490, `media-18→media-4` 1231934) — все с
  `clock_drift_or_inconsistent_offset`.
- **AC-16/AC-17/R-012 п.11/5.7**: чётко разделено: Node-тест проверяет возвращаемое значение
  `validateForm`; связка `validateForm` → `#form-error` (`role="alert"`) → отсутствие
  `POST /api/jobs` — логика `app.js`, проверяется статически/серверными тестами. Это
  соответствует коду: `#form-error` с `role="alert"` уже есть в `index.html`, а `app.js:117-128`
  содержит обработчик submit, который можно проверить статически/через `test_web.py`.
- **Node.js 18+ в installation.md**: R-011 (spec-v5.md:446-450), AC-09 (761), AC-20 (772) и
  A-13 требуют зафиксировать Node.js 18+ в разделе dev-профиля `docs/installation.md`; в текущем
  `docs/installation.md` уже есть `--profile dev` / `-Profile dev` и раздел Manual installation с
  `dev.txt`, так что правка реализуема и не противоречит остальным документам.
- **Статическая проверка JS**: R-012 п.10 (521-526), AC-16 (768), AC-19 (771), A-05 и 5.7
  ограничивают запрет контекстом `min_support`/`min-support` и прямо разрешают посторонние
  литералы (например, `toFixed(4)` в `src/acoustic_sync/web/static/app.js:51`). Проверка
  реализуема без ложных срабатываний.

## 2. Числа, диагностика и эталон

Сверено скриптом по `results/e2_parallel_filetmp/sync_map.json`:

- `matches`: 432; `support` 4–7 — 407 (`weak_local_verification` 403,
  `clock_drift_or_inconsistent_offset` 4); `support >= 8` — 25 (18 `verified` принятых и 7
  `weak_local_verification` с `support=8`). Распределение: 4 — 169, 5 — 134, 6 — 79, 7 — 25,
  8 — 7, >8 — 18 (8860…25341).
- Суммы `len(anchor_positions)`: 2321 / 1995 / 326; `evidence.verification_windows`: 449 / 172 /
  277; принято 18, групп 6, unmatched 2 (`media-18`, `media-19`).
- `confidence` = 0.0 и `accepted=false` у всех 407 слабых; `score_components` присутствует только
  у 18 принятых (у 7 `weak_local_verification` с `support=8` его нет — см. находку MINOR выше).
- `media-18`: первый связанный match — `media-18→media-0` (`support=6`);
  `media-18→media-7` (`support=8`, `confidence=0.0`) существует; `media-19`: первый связанный —
  `media-19→media-0` (`support=6`), проверяемых кандидатов нет; у обоих все связанные записи с
  `confidence=0.0`. Правило `align()` (`alignment_graph.py:42-47`) выбирает первый related match
  при равном `confidence`, поэтому `reason` действительно станет `insufficient_evidence` при 8.
  У 403 слабых `offset_samples`/`evidence.offset_samples` совпадают и кратны 512.
- Статистика эталона: `fingerprints=3345157`, `reference_streams=20`,
  `matching_seconds=276.4055`, `fingerprinting_seconds=47.1101`, `verification_seconds=229.2861`,
  hits/misses 0/20, `accepted_matches=18`.
- Таблица 5.5 арифметически сходится с распределением: 4 → 0/432, 5 → 169/263, 6 → 303/129,
  7 → 382/50, 8 → 407/25, 9 → 414/18, 100000 → 432/0/0/0/20. При 9–8860 принятые 18/6/2
  сохраняются; при >8860 пропускается кандидат с `support=8860`.
- `schemas/sync_map.json`: `matches` — массив объектов без обязательных полей, `statistics` и
  `config` не описаны, `additionalProperties` не запрещён; `schema_version` можно оставить
  `"1.0"`. `config.to_dict()` и `asdict(config)` уже пишутся в sync_map, run_report и манифест
  (`engine.py:188`, `pipeline.py:60`, `preprocess.py:96-98`), поэтому `config.min_support`
  появится автоматически.

## 3. Соответствие брифу (пп. 1–12)

| Пункт brief.md | Где в spec-v5 / проверка |
| --- | --- |
| 1. Не проверять кандидатов с support < порога | R-001, R-008, AC-01, AC-07; отсев до `refine()` в `match_reference` (tasks.py:48-84) реализуем |
| 2. Единый параметр, default 8, прежнее поведение по умолчанию | R-002, R-015, R-016, R-017; `confidence.py:22` сейчас содержит жёсткий `support < 8`, заменяется параметром с default из config |
| 3. `alternative_support` как раньше, с учётом слабых | R-003, AC-02; `candidates()` не меняется |
| 4. Принятые результаты/сдвиги/группы/unmatched; диагностические изменения показаны | R-004, R-006, R-007, 1.4, A-01/A-02/A-11; 1.4 показывает 407 записей, 4 сдвига, unmatched reason |
| 5. Статистика пропусков | R-005, AC-04; `skipped_low_support_candidates` |
| 6. Тесты на пропуск и неизменность | R-012 п.4-8, AC-03/05/07 |
| 7. Замер до/после, фиксация | R-013, 4.4, AC-11, AC-18 |
| 8. Документация matching/dev/usage | R-011, AC-09; дополнительно installation/json-contracts/architecture/requirements/validation-report/README для устранения противоречий |
| 9. Config/CLI/API/UI, валидация, default, передача в воркеры, без прочих параметров | R-014…R-018, 5.3/5.4; `min_support` в payload `engine.py:142-143` |
| 10. Доступная подсказка, английский, улучшение Confidence, localStorage, клиент+сервер | R-018, R-019, 5.4/5.7, AC-16/17 |
| 11. Тесты настройки, Config/CLI/веб/JS, влияние на отсев и confidence | R-012 п.1-3/9/11, R-021, AC-13/15/17/20 |
| 12. Связь с ускорением, поведение при изменённом пороге | 1.2, 5.5, R-013, AC-18 |

Вне рамок брифа новых пользовательских требований нет; `settings.js`, Node-тест, pytest-обёртка и
`setup-node` — способ выполнения п.11 брифа (тесты JS-сохранения) и п.10 (localStorage/валидация).

## 4. Реализуемость, окружение и границы

- Окружение проверено: Node `v24.15.0`, Python `3.14.4`; базовый полный прогон
  `.venv/bin/python -m pytest -q -m 'not ffmpeg'` — **181 passed, 1 deselected, 28 subtests**.
- CLI: `_common` в `cli.py:15-24` общий для `run`/`extract`/`match`; добавление
  `--min-support` с default из Config и последующая валидация через `Config(...)` реализуемы.
  Нецелое значение отсекает argparse (код 2), целое вне диапазона — `ValueError` в `Config` до
  обработки, `main` возвращает 1 (`cli.py:152-154`).
- Web: `JobRequest` Pydantic v2, `field_validator` доступен; строгая проверка `type(v) is int`
  отклоняет `True`, `8.0`, `8.5`, строки, `None`; отсутствие поля даёт default 8 (валидатор не
  запускается на default). `JobManager._run` получает команду — `--min-support` добавляется без
  изменения остальных аргументов.
- JS/UI: `index.html` уже подключает `/static/app.js` с `defer`, содержит `#form-error`
  (`role="alert"`) и `.hint` с `id`; `app.js` уже хранит `{version: 1, fields, preset}` в
  `acoustic-sync.settings` и использует `Object.fromEntries(new FormData(...))` — перенос в
  `settings.js` с API из 5.7 реализуем. `index.html` не имеет `novalidate` у `#job-form` — это
  разрешённая правка.
- Тесты/CI/упаковка: `tests/unit/test_web.py:37` проверяет `"0-100 threshold"` (будет обновлён по
  4.2/4.3), `request_values` (строка 26) обновляется; `test_web.py:117` уже ждёт 404 для
  `/static/jobs.py`; CI job `test` (`ci.yml:41`) содержит шаг pytest, `setup-node` добавляется до
  него; `scripts/check-package.py` проверяет `index.html` и дополняется `settings.js`;
  `pyproject.toml` (`web/static/*`, `web/static/**/*`) и `MANIFEST.in`
  (`recursive-include src/acoustic_sync/web/static *`) уже включают новый файл.
- `docs/installation.md` содержит dev-профиль и ручную установку — предупреждение о Node.js 18+
  вписывается; `docs/development.md` пока не упоминает Node (будет обновлён по R-011).
- Границы: все требуемые правки входят в R-014; `candidates.py`, `refinement.py`,
  `alignment_graph.py`, схемы и экспорт не затрагиваются. Обязательные изменения вне scope не
  обнаружены. `apps/web`/иных модулей в проекте нет (это FastAPI-приложение), новых эндпоинтов
  не требуется.

## 5. Находки

Обе находки — MINOR (см. JSON выше):

1. spec-v5.md:575-579, 904-905, 763 против 554-557, 770 — несогласованный обязательный набор
   контрольных прогонов при изменённом `min_support` (9 + опционально 5/4/100000 против полной
   таблицы 5.5). Рекомендация: привести R-013/4.4/AC-11 к AC-18 (все 4/5/6/7/9/100000
   обязательны) либо явно смягчить AC-18/AC-11.
2. spec-v5.md:754, 757 — неточности описания состава `evidence` в AC-02/AC-05
   (`score_components` у 7 из 25 отсутствует; `offset_seconds` не поле `evidence`). В
   R-006/AC-05 суть изложена верно; нужно согласовать формулировки, чтобы проверочный скрипт не
   искал отсутствующие ключи.

## 6. Что не проверялось

- Код и тесты ещё не изменены (этап проверки спецификации), поэтому фактический запуск Node-теста
  `tests/js/settings.test.js`, pytest-обёртки, `setup-node` в CI и новых web-тестов не выполнялся;
  проверена только реализуемость по текущему коду и окружению.
- Фактический прогон контрольного набора с новым `min_support` и сравнение с эталоном не
  выполнялись; числа подтверждены по сохранённому эталону и исходникам.
- Матрица CI (3 OS × Python 3.12/3.13) не запускалась; проверены структура `ci.yml` и
  совместимость команд.
