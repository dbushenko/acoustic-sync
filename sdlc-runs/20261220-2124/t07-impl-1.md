# t07 — реализация (документация)

Статус: done. Код, тесты, спецификация и план не изменялись; `docs/development.md`,
`docs/installation.md`, `docs/validation-report.md` не трогались (их закрывают t05/t08).

## Обновлённые файлы и разделы

- `docs/matching.md`
  - Candidate search: отсев после пересчёта `support` и до `refine()`, шаг candidate
    search -> skip -> local FFT verification; default 8, диапазон 4–100000, нижняя граница 4
    (порог первичного поиска), верхняя 100000 как политика валидации; неизменность
    `candidates()`, modes, полей кандидата, `alternative_support` и порядка записей; единый
    порог с `confidence()`.
  - Parallel matching and the fingerprint cache: убрано «every candidate still goes through
    the unchanged local verification»; отмечено, что `min_support` не входит в ключ кэша и
    смена порога не инвалидирует отпечатки.
  - Local FFT verification: `refinement.py` только для `support >= min_support`.
  - Confidence and gates: «Fewer than eight» заменено на `min_support`; параметр
    `confidence()`.
  - Новые разделы «Diagnostics for skipped candidates» (условная форма записи по 5.1,
    `verification_skipped`, `reason=insufficient_evidence`, отсутствие полей проверки и
    `score_components`, голосованный сдвиг, `statistics.skipped_low_support_candidates`,
    неаддитивность контракта, 4 изменённых сдвига на контроле) и «Unmatched clips»
    (фактическое правило `align()`: первый related match при равном `confidence`;
    `media-18`/`media-19`, `insufficient_evidence` без изменения состава/порядка/confidence;
    при 100000 все 20 unmatched).
  - Validation scenarios: старый счётчик тестов убран, ссылка на validation-report/development
    с пометкой об историчности.
- `docs/usage.md`
  - Options: строка `--min-support` (run/extract/match, default 8, 4–100000, extract только
    пишет в manifest config).
  - Новый абзац про ошибки argparse (код 2) и Config (код 1), отсутствие молчаливого зажима,
    strict-валидацию в Config/API/форме, staged-повтор `match --min-support N` без `extract`.
  - `Config` и `statistics`: `min_support`, `skipped_low_support_candidates`.
  - Web UI: поле **Min support**, английские подсказки и `aria-describedby`, `novalidate`,
    сообщение в `#form-error` (`role="alert"`), отсутствие POST при ошибке, HTTP 422,
    localStorage (ключ/версия, старые настройки, некорректное сохранённое значение, сбой
    хранилища), отсутствие дублирования default/границ в JS, Node-тест и pytest-обёртка,
    Node.js 18+ со ссылками.
  - Fingerprint cache: пропуск слабых до локальной проверки, кэш не обходит порог.
  - Review results: диагностика пропущенных записей, изменение `unmatched_clips.reason`,
    совместимость старых результатов/манифестов/настроек/job-записей, `schema_version` 1.0.
- `docs/json-contracts.md`
  - Config: strict integer `min_support` 4–100000, default 8, попадание в `config`
    manifest/sync_map/run_report.
  - media_manifest: старые манифесты без `config`/`min_support` валидны, порог берётся из
    текущего запуска.
  - sync_map: условная структура `matches` (проверенные vs пропущенные), полный перечень
    отсутствующих полей проверки/`score_components`, `verification_skipped`, голосованный
    сдвиг; явное предупреждение о неаддитивном изменении диагностического контракта и
    `unmatched_clips.reason`.
  - `statistics`: аддитивный `skipped_low_support_candidates`; `config.min_support` аддитивен;
    старые документы валидны, схемы и `schema_version: "1.0"` не меняются.
- `docs/architecture.md`
  - Диаграмма: `candidates -> support skip (min_support) -> local FFT verification`.
  - Stage contracts: валидация `min_support` в `Config`, передача из CLI/веб-запроса через
    Config в payload воркеров и `confidence()`, единый порог для отсева и гейта, отсутствие
    порога в ключе кэша, чтение порога только из текущего запуска.
  - Новый раздел «Web UI settings module»: `settings.js` (классический скрипт, загрузка до
    `app.js`, выдача через allowlist `/static/{name}`, без изменения CSP, без дублирования
    default/границ), `novalidate`/`#form-error`, серверная валидация 422, fallback 8 для
    старых job, Node-тест и pytest-обёртка.
  - Resource ownership: кэш не затрагивается сменой `min_support`, отсев и гейты не обходятся.
- `docs/requirements.md`
  - Функциональные п.3–4 и Operational requirements: `min_support`/порог/пропуск,
    `skipped_low_support_candidates`, фактический `unmatched_clips.reason`, strict-валидация,
    CLI/API/UI, совместимость, Node.js 18+ для JS-тестов.
  - Acceptance evidence: числа 181 тест + 28 subtests и прежний browser QA явно помечены как
    исторические (2026-12-20, до изменения), актуальные результаты перенаправлены на
    validation-report/development; будущему t08 не противоречит.
- `README.md`
  - Шаг 4: описаны поле **Min support**, назначение support, default 8, диапазон 4–100000,
    риск повышения/понижения; подсказки на английском, как остальной UI.
  - Сохранение настроек (включая Min support) в браузере и сброс очисткой хранилища.
  - Раздел «Для разработчиков»: Node.js 18+ только для JS-тестов, установщики его не ставят,
    ссылки на `docs/installation.md` и `docs/development.md`.

## Проверки (grep/ссылки)

- Grep по разрешённым файлам на устаревшие формулировки:
  `every candidate|all candidates still|fewer than eight|including rejected|evaluated candidates|checked only|only checked|manually checked|hard-coded|threshold is (fixed|always)|восемь`
  — совпадения только в корректном контексте: «threshold of 4 therefore passes every
  candidate», «Every candidate with `support >= min_support` still goes through ...»,
  «`matches` keeps one record for every candidate returned by `candidates()`». Устаревших
  утверждений о безусловной проверке каждого кандидата/наличии полей проверки/жёстком
  пороге 8/ручной проверке JS не осталось.
- Отдельно проверено: `181` встречается только в `docs/requirements.md` в исторической
  пометке; в `docs/matching.md` старый счётчик заменён ссылкой.
- Локальные markdown-ссылки в шести изменённых файлах существуют (скрипт проверки: `MISSING`
  не выведено).
- Автотесты в t07 не запускались (изменена только документация; код/тесты не менялись).
  Полный прогон — в t09 по плану.

## Отложено на t08 (не выдумывалось)

- Численные результаты контрольных прогонов при `min_support` 4, 5, 6, 7, 8, 9, 100000,
  таблица 5.5, тайминги и обновление `docs/development.md` / `docs/validation-report.md`.
- Актуальное число тестов, фиксация окружения замера и историческая таблица «до/после» в
  development/validation-report. В t07 новые числа не вносились; в requirements/matching
  старые значения помечены историческими или заменены ссылками.

## Примечания

- `docs/development.md` и `docs/installation.md` уже содержат Node.js 18+, команды JS-теста,
  pytest-обёртку и `setup-node` (реализовано в t05); в t07 они не изменялись и на них даны
  ссылки.
- Код, тесты, схемы и спецификация/план не изменялись; git commit не выполнялся.
