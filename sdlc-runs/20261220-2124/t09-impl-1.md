# t09 — финальная регрессия, аудит R-014 и целостность поставки

## Команды и результаты

- `.venv/bin/python -m pytest -m 'not ffmpeg' -q` → `292 passed, 1 deselected, 1 warning, 28 subtests passed`, exit 0. Включает `tests/unit/test_web_settings_js.py`.
- `node --test tests/js/settings.test.js` (Node v24.15.0) → `tests 18, pass 18, fail 0`, exit 0.
- `.venv/bin/python scripts/check-dependencies.py` → runtime 8, web 20, dev 34, build 6 installed exact pins; active dependency closures OK, exit 0.
- `.venv/bin/python -m build --no-isolation` → sdist и wheel собраны, exit 0.
- `.venv/bin/python scripts/check-distributions.py` → sdist содержит docs/installers/locks/tests/assets; wheel содержит только `acoustic_sync` и dist-info, exit 0.
- Установленный wheel: создано отдельное окружение `/tmp/t09-venv` вне checkout; wheel `dist/acoustic_sync-0.1.0-py3-none-any.whl` установлен (`pip install --no-deps`, см. ограничения); `/tmp/t09-venv/bin/python scripts/check-package.py` → `Installed acoustic-sync 0.1.0: entry point, 2 schemas and web assets present`, exit 0; `/tmp/t09-venv/bin/acoustic-sync --help` → exit 0; в `site-packages/acoustic_sync/web/static/` присутствуют `app.js`, `index.html`, `settings.js`, `style.css`; в wheel `settings.js` также присутствует.
- Исходные данные не трогались: `results/e2_parallel_filetmp/sync_map.json` sha256 `d7810e38…91749f`, mtime 2026-12-20 20:10:09; `results/t11/e2/manifest.json` mtime 2026-12-10 18:57:34. Контрольные прогоны t08 не повторялись. `git commit` не выполнялся.

## Аудит R-014

- Diff с HEAD (`ba26168`) затрагивает только разрешённые файлы: `config.py`, `cli.py`, `matching/{confidence,engine,tasks}.py`, `web/app.py`, `web/jobs.py`, `web/static/{index.html,app.js,settings.js}`, `scripts/check-package.py`, `.github/workflows/ci.yml` (только `setup-node` в job `test`), тесты и документацию.
- Запрещённые R-014 модули без diff: `candidates.py`, `refinement.py`, `alignment_graph.py`, `contracts.py`, `schemas/`, `export/`, `timeline/`, `matching/cache.py` (проверено `git status --short -- <пути>` — пусто, и `git diff --stat`).
- `web/app.py`: только allowlist `{"app.js", "settings.js", "style.css"}` и `JobRequest.min_support` со строгим before-валидатором 4–100000 от `MIN_SUPPORT_MIN/MAX`; CSP и прочие правила безопасности не менялись (тест сверяет весь `EXPECTED_CSP`). Новых эндпоинтов нет.
- `web/jobs.py`: только импорт `DEFAULT_MIN_SUPPORT`, нормализация отсутствующего `min_support` в `submit` и передача `--min-support` в команду `_run` с fallback для старых job-записей.
- Новых параметров, кроме `min_support`, нет; новых npm-файлов/`package.json`/lock-файлов нет. Новые файлы: разрешённый `web/static/settings.js`, `tests/js/settings.test.js`, `tests/unit/{test_web_settings_js.py,test_min_support.py,test_cli.py}` и каталог прогона `sdlc-runs/`.
- Существующие тесты не удалены: удалённых `def test_` нет, добавлено 93 assert-строки против 1 удалённой привязанной к старому тексту подсказки проверки (`"0-100 threshold"` → `THRESHOLD_HINT` и сверка полного CSP), что разрешено R-012.

## Падение новых тестов на исходной ревизии

Создан отдельный worktree `git worktree add --detach /home/dim/Work/acoustic/_head-check HEAD` (HEAD `ba26168`), рабочая копия не откатывалась. В worktree скопированы `tests/unit/test_min_support.py`, `tests/unit/test_web_settings_js.py`, `tests/js/settings.test.js`; запуск с `PYTHONPATH=<worktree>/src` и `.venv` проекта:

- `pytest tests/unit/test_min_support.py -q` → exit 2: `ImportError: cannot import name 'DEFAULT_MIN_SUPPORT' from 'acoustic_sync.config'`.
- `pytest tests/unit/test_web_settings_js.py -q` → exit 1: `test_settings_js_node_suite` failed (отсутствует `settings.js`).
- `node --test tests/js/settings.test.js` → exit 1, `test failed`.
После проверки worktree удалён (`git worktree remove --force`). Требование «минимум один новый тест падает на исходной ревизии» выполнено.

## Внесённые исправления (в разрешённых файлах)

- `tests/unit/test_min_support.py` (пробелы из t02-qa-1): в `test_parallel_serial_identical_with_counter` добавлен слабый клип с `support=7`, теперь пропуск ненулевой (`skipped_low_support_candidates == 1`) и совпадает для `workers=1`/`workers=2`; в `test_checked_insufficient_evidence_is_not_counted_as_skipped` добавлен случай проверенного кандидата с малым `span_seconds=0.5` (`reason=insufficient_evidence`, сохранены поля проверки и `score_components`, `verification_skipped` отсутствует, в счётчик пропусков не входит). Число тестов осталось 292.
- `docs/premiere-validation.md` (minor из t08-qa-1): число `181 tests plus 28 subtests` помечено как историческое (до изменения порога), указан актуальный результат `292 tests plus 28 subtests` и 18 Node-тестов; ссылка на validation report.
- `docs/json-contracts.md` (minor из t07-qa-1): уточнено условие наличия полей `evidence` — ранние отказы refinement не имеют `score_components`/дрейфа, `score_components` добавляется для `verified: true` и сохраняется у проверенных-но-отклонённых, отказы refinement (включая `clock_drift_or_inconsistent_offset`) его не имеют.
- `docs/usage.md` (minor из t07-qa-1): перечень полей `statistics` дополнен `fingerprints`, `reference_streams`, `matching_seconds` (и приведён к фактическим ключам `engine.py`).
- Minor t07 про настоящие формулировки в `docs/requirements.md`/`docs/matching.md` закрыт фактом выполнения t08: текущие числа уже записаны в validation-report/development, формулировки «are recorded» стали истинными; отдельная правка не потребовалась.

## Документация R-011

Проверено согласование `development.md`, `validation-report.md`, `requirements.md`, `matching.md`, `usage.md`, `json-contracts.md`, `premiere-validation.md`, `installation.md`, `architecture.md`, `README.md`: актуальное число тестов `292 passed + 28 subtests`, Node 18/18, исторические 181/276.406 s помечены «до изменения»; зафиксированы Node.js 18+, команды JS-теста, `setup-node@v4` (Node 22) и Node 24 в локальном окружении; контрольные числа t08 (407 пропущено / 25 проверено / 326 позиций / 277 окон / 18 принято / 6 групп / 2 unmatched, пороги 4–9 и 100000) на месте.

## Ограничения

- Полный `pip install` wheel с зависимостями в `/tmp/t09-venv` не завершён: загрузка PyPI в окружении крайне медленная (timeout 300 s на скачивании numpy). Поэтому wheel установлен `--no-deps`; `check-package.py` и `acoustic-sync --help` выполнены в этом отдельном окружении и прошли, `settings.js` в установленном пакете подтверждён. Зависимости в нём не проверялись (их закрытие проверено в `.venv` через `check-dependencies.py`).
- Локальный Python 3.14 не равен CI-матрице 3.12/3.13; FFmpeg-тесты и реальные медиа/Premiere не проверялись (1 ffmpeg-тест deselected). Повторные контрольные прогоны t08 не выполнялись.
- Сборка создала игнорируемые `dist/` и `build/` (в git не попадают).
