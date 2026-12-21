# t01 — реализация `Config.min_support` и константы порога

## Что сделано
- В `src/acoustic_sync/config.py` объявлены константы `DEFAULT_MIN_SUPPORT = 8`,
  `MIN_SUPPORT_MIN = 4`, `MIN_SUPPORT_MAX = 100000` (рядом с прочими константами модуля).
- В `Config` добавлено последним полем `min_support: int = DEFAULT_MIN_SUPPORT`;
  порядок значений и валидация существующих полей не изменены.
- В `__post_init__` добавлена строгая проверка: `type(self.min_support) is not int`
  или значение вне 4..100000 → `ValueError("min_support must be an integer between 4 and 100000")`.
  Проверка `type(...) is not int` отсекает `bool` (подкласс `int`), а также float (включая 8.0), str, None.
- `to_dict()` (через `asdict`) автоматически включает `min_support`.

## Изменённые файлы
- `src/acoustic_sync/config.py`
- `tests/unit/test_contracts.py`

## Тесты
- Расширен существующий `test_config_rejects_wrong_python_types` случаями
  `min_support` = True / 8.0 / 8.5 / "8" / None (без ослабления существующих кейсов).
- Добавлены:
  - `test_min_support_constants_and_default` — значения констант и дефолт 8;
  - `test_config_accepts_min_support_bounds` — границы 4 и 100000 принимаются;
  - `test_config_rejects_invalid_min_support_with_range_message` — 3, 100001, 8.0, 8.5,
    True, "8", None отклоняются `ValueError`, текст содержит `min_support`, `4`, `100000`;
  - `test_config_min_support_serialization_and_field_order` — порядок полей прежний,
    `min_support` последний; `to_dict()`/`asdict()` содержат значение (9 и дефолт 8);
  - `test_config_positional_creation_still_works` — позиционное создание старых вызовов
    (10 аргументов) работает, `min_support` получает дефолт 8.

## Команды и результаты
- `.venv/bin/python -m pytest tests/unit/test_contracts.py -q` → `81 passed in 1.42s` (exit 0).
- Проверка падения на исходной ревизии: временно подставлен `git show HEAD:src/acoustic_sync/config.py`,
  прогон `tests/unit/test_contracts.py` → ошибка коллекции (импорт отсутствующих констант `MIN_SUPPORT_*`)
  и падение новых тестов; после восстановления файла — `81 passed`. Изменения не закоммичены.
- `git status --porcelain`: изменены только `src/acoustic_sync/config.py` и
  `tests/unit/test_contracts.py` (плюс неотслеживаемая папка прогона `sdlc-runs/`).

## Отклонения/риски
- Отклонений от плана нет. Потребители порога, CLI, веб, документация и схемы не затронуты.
- Примечание: текст ошибки использует диапазон в формате «between 4 and 100000»; если
  последующие задачи/QA ожидают иную формулировку (например, «4–100000»), её легко
  уточнить, но требование «упоминание min_support и диапазона» выполнено.
