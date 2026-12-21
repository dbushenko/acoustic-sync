# t03 — CLI `--min-support` и запись порога в манифест

## Что сделано

- `src/acoustic_sync/cli.py`:
  - В `_common` добавлена опция `--min-support` (`type=int`, default
    `DEFAULT_MIN_SUPPORT`, help с диапазоном `MIN_SUPPORT_MIN–MIN_SUPPORT_MAX` и
    `default {DEFAULT_MIN_SUPPORT}`). Опция автоматически присутствует в `run`,
    `extract`, `match`; `export`/`serve`/`clear-cache`/`doctor` не затронуты.
  - Значение передаётся в `Config(..., min_support=args.min_support)`.
  - Недопустимое целое отклоняется валидацией `Config` до проверки FFmpeg и до
    вызова стадий; ошибка ловится существующим `except Exception`, логируется и
    возвращает код 1. Каталоги/файлы не создаются (`configure` без пути лог не
    пишет). Нецелое значение отклоняет argparse (код 2) до `main`-обработки.
  - Остальные опции и их default не изменены.
- `extract` уже пишет `config.to_dict()` в манифест (`preprocess.py` не менялся);
  `min_support` попадает туда через `Config.to_dict()`.
- Тесты:
  - Новый `tests/unit/test_cli.py` (35 тестов): default == `Config().min_support`
    для трёх подкоманд; `--help` показывает опцию с `4–100000` и `default 8`;
    неизменность остальных default; передача default/9/4/100000 в `Config` для
    `run`/`extract`/`match` (с перехватом стадий); коды 2 для `8.5`/`abc`; коды 1
    для `3`/`100001` до вызовов стадий и без новых файлов; `extract` через CLI с
    замоканными FFmpeg/пробами пишет `manifest["config"]["min_support"] == 9`;
    старый манифест без `config` принимается матчингом с текущим `Config`
    (default 8).
  - `tests/unit/test_extraction.py`: добавлен
    `test_extract_records_min_support_in_manifest` — `Config(min_support=9)` даёт
    `manifest["config"]["min_support"] == 9` (в результате и в JSON-файле).
  - Существующие тесты не изменялись и не ослаблялись.

## Команды и результаты

- `.venv/bin/python -m pytest tests/unit/test_cli.py tests/unit/test_extraction.py -q`
  → `71 passed in 2.21s` (exit 0).
- `.venv/bin/python -m pytest -m 'not ffmpeg' -q`
  → `269 passed, 1 deselected, 1 warning, 28 subtests passed in 16.76s` (exit 0).
- Проверка падения на исходной ревизии: временно подставлен
  `git show HEAD:src/acoustic_sync/cli.py` (t01/t02 изменения оставлены), прогон
  `tests/unit/test_cli.py` → `22 failed, 13 passed` (падают проверки нового
  парсера/help/проброса/ошибок/манифеста). После восстановления файла —
  `35 passed`. Изменения не закоммичены.

## Отклонения/риски

- Отклонений от плана нет; `preprocess.py`, движок, веб, схемы и документация не
  менялись (поле `config.min_support` в схеме не требуется — `config` расширяемый).
- `test_extraction.py` изменён только добавлением нового теста.
