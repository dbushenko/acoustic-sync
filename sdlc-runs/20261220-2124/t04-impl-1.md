# t04 — Web API/JobManager: `min_support` в job и команде запуска

## Что сделано

- `src/acoustic_sync/web/app.py` (только `JobRequest.min_support`, R-014/R-017):
  - Импортированы `DEFAULT_MIN_SUPPORT`, `MIN_SUPPORT_MIN`, `MIN_SUPPORT_MAX` из
    `acoustic_sync.config`.
  - В `JobRequest` добавлено `min_support: int = DEFAULT_MIN_SUPPORT`.
  - Явный `@field_validator("min_support", mode="before")`: допускается только
    `type(value) is int` в диапазоне `MIN_SUPPORT_MIN`–`MIN_SUPPORT_MAX`. `bool`
    (подкласс `int`), `8.0`/`8.5`, `"8"`, `None`, списки/объекты и значения вне
    диапазона отклоняются сообщением `min_support must be an integer between 4 and
    100000` → Pydantic/FastAPI дают HTTP 422 до создания job. Отсутствие поля берёт
    default 8. Allowlist `/static`, CSP, no-store, сессии, остальные поля и
    эндпоинты не изменены.
- `src/acoustic_sync/web/jobs.py`:
  - Импорт `DEFAULT_MIN_SUPPORT`.
  - `JobManager.submit(values)` делает копию `values`, применяет
    `setdefault("min_support", DEFAULT_MIN_SUPPORT)`: заполняет только отсутствующее
    поле, явное значение (4/9/100000) не подменяется, входной словарь вызывающего не
    мутируется. Значение попадает в job → `status.json`, snapshot `/api/jobs/{id}` и
    элементы `/api/jobs`.
  - `JobManager._run` добавляет в команду
    `--min-support str(job.get("min_support", DEFAULT_MIN_SUPPORT))`.
  - Загрузка старых записей `status.json` не менялась: поле не требуется, файл не
    переписывается; `_run` для записи без поля передаёт `--min-support 8`.
- `tests/unit/test_web.py`:
  - `request_values` дополнена `"min_support": 8`; существующие тесты и проверки
    security/no-store/CSP не изменены и не ослаблены.
  - Новые тесты:
    - `test_invalid_min_support_rejected_without_job` (параметризация: 3, 100001,
      8.5, 8.0, True, False, "8", None, [], {}) → 422, `manager.jobs` пуст,
      `status.json` не создан;
    - `test_min_support_default_and_bounds_are_saved` (отсутствие поля → 8; 4, 8,
      100000) — значение в ответе POST, `/api/jobs`, `/api/jobs/{id}` и
      `status.json`;
    - `test_submit_fills_missing_min_support_and_keeps_explicit` — прямой `submit`
      с явным 9 сохраняет 9, без поля — 8, входной словарь не мутируется;
    - `test_run_command_carries_min_support` — через перехват `Popen` проверено
      `--min-support 9` в аргументах команды;
    - `test_legacy_job_without_min_support_loads_and_runs_with_default` — старая
      запись `status.json` без поля загружается/читается snapshot, файл не
      переписывается при загрузке, `_run` передаёт `--min-support 8` и завершается
      штатно.

## Команды и результаты

- `.venv/bin/python -m pytest tests/unit/test_web.py -q` → `39 passed, 1 warning`
  (exit 0).
- `.venv/bin/python -m pytest tests/unit/test_web_server.py -q` → `3 passed` (exit 0).
- `.venv/bin/python -m pytest -m 'not ffmpeg' -q` → `286 passed, 1 deselected,
  1 warning, 28 subtests passed` (exit 0).
- Проверка падения на исходной ревизии без отката рабочей копии: исходные
  `web/app.py` и `web/jobs.py` из `git show HEAD:` подставлены в копию
  `src/acoustic_sync` в `/tmp/t04-orig` (изменения t01–t03 сохранены), запуск с
  `PYTHONPATH=/tmp/t04-orig` (проверено, что импортируется
  `/tmp/t04-orig/acoustic_sync/web/app.py`) →
  `17 failed, 22 passed` (падают все новые тесты, существующие проходят). После
  прогона временная копия удалена; рабочая копия не откатывалась. Изменения не
  закоммичены.

## Отклонения/риски

- Отклонений от плана нет; HTML/JS, allowlist статики, документация и прочие модули
  не менялись (остальное — в t06/t07).
- Старая job-запись с явным некорректным `min_support` (не по контракту) не
  обрабатывается отдельно — по R-017 используется только безопасное чтение
  отсутствующего поля.
