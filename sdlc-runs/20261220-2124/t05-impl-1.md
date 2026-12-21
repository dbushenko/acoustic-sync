# t05 — `settings.js`, Node-тест, pytest-обёртка, CI, упаковка и Node-предпосылка

## Что сделано

- Новый `src/acoustic_sync/web/static/settings.js` (R-020, 5.7):
  - классический IIFE (`"use strict"`), без `import`/`export`/`require`; на верхнем
    уровне и в экспортируемых функциях нет обращений к `document`/`window`/
    `localStorage`/таймерам; в конце устанавливает `globalThis.AcousticSyncSettings`
    (в браузере то же значение — `window.AcousticSyncSettings`).
  - API: `STORAGE_KEY = "acoustic-sync.settings"`, `VERSION = 1`,
    `NUMERIC_FIELDS = ["confidence_threshold", "workers", "min_support"]`,
    `fieldsFromForm`, `convertNumericFields`, `readSettings`, `restoreSettings`,
    `saveSettings`, `validateForm`.
  - `fieldsFromForm`: именованные `INPUT`/`SELECT`/`TEXTAREA`, игнорирует
    безымянные, `disabled`, `BUTTON` и input-кнопки (`button`/`submit`/`reset`/
    `image`); работает с реальной формой и `{elements: [...]}`/array-like.
  - `convertNumericFields`: копия объекта, `Number(...)` только для присутствующих
    ключей `NUMERIC_FIELDS`; отсутствующие поля не добавляются, дефолтов нет.
  - `readSettings`: только JSON-объект с `version === 1` и `fields` — обычным
    объектом (не `null`/массив); иначе `null`; ловит отсутствующий/бросающий
    storage, пустой/битый JSON и нестроковый результат `getItem`.
  - `restoreSettings`: применяет только строковые сохранённые значения к
    именованным `INPUT`/`SELECT`/`TEXTAREA`; отсутствующие поля не трогает
    (старый localStorage без `min_support` оставляет HTML-значение 8); возвращает
    настройки или `null`; ошибки не пробрасывает (включая бросающий `elements`).
  - `saveSettings`: пишет `{version: 1, fields, preset}` в `STORAGE_KEY`; `preset` —
    строка или `undefined` (тогда ключ отсутствует в JSON); ошибки storage/
    сериализации/формы подавляет.
  - `validateForm`: первая ошибка или `null`; обязательные контролы после `trim`
    (`<Label> is required.`), числовые поля — целое (`Number` + `Number.isInteger`)
    в пределах `min`/`max` из атрибутов
    (`<Label> must be a whole number from <min> to <max>.`); Label — `aria-label`
    → связанный `labels` → `name`; пустое/нечисловое/дробное/вне диапазона
    отклоняется; Min support при 3/100001/8.5/пустом/нечисловом даёт
    `Min support must be a whole number from 4 to 100000.`; Confidence/Workers
    берут свои диапазоны из атрибутов; `validationMessage` не используется.
  - Собственных default/границ `min_support` и литерала 8 в модуле нет; числовые
    литералы модуля — только `0` и `1` (`VERSION`); значения/границы — из
    переданных полей и атрибутов.
- Новый `tests/js/settings.test.js` (R-012 п.11, AC-17): только `node:test`,
  `node:assert/strict`, `node:fs`, `node:path`; загружает модуль через `path` от
  `__dirname`; без npm/сети/FFmpeg. 18 тестов: экспорт API без DOM; `fieldsFromForm`
  (именованные/безымянные/disabled/кнопки, array-like); `convertNumericFields`
  (включая `min_support`, без мутации и дефолтов); `readSettings` (валидный v1,
  версии 2/"1"/без версии, `fields` null/массив/строка, битый/пустой JSON,
  null/undefined/бросающий storage); `restoreSettings` (применение строк, старые
  настройки без `min_support` → 8, нестроковые значения игнорируются, некорректное
  значение остаётся видимым и блокируется `validateForm`, битые данные/версии/
  недоступный storage → null без изменений, бросающая форма, не-контролы);
  `saveSettings` (version 1, `fields.min_support`, preset/без preset, round-trip,
  подавление ошибок storage/формы); `validateForm` (валидные границы 4/8/100000,
  Confidence 0/70/100, Workers 1/8/64; отказ 3/100001/8.5/4.5/пусто/пробелы/abc/-1;
  сообщения Confidence/Workers; пустые Source folder/Output XML path/Exact frame
  rate; порядок ошибок; aria-label → label → name и игнор `validationMessage`;
  игнор безымянных/disabled/кнопок).
- Новый `tests/unit/test_web_settings_js.py`: `shutil.which("node")`, проверка
  `node --version` ≥ 18, при отсутствии/старой версии/неудачном запуске —
  `pytest.fail` с понятным сообщением (без `skip`); запуск
  `node --test <repo>/tests/js/settings.test.js` с `timeout=120`; при ненулевом
  коде — `pytest.fail` с stdout/stderr; маркер `ffmpeg` не используется.
- `.github/workflows/ci.yml`: в job `test` после `setup-python` и до pytest добавлен
  `actions/setup-node@v4` с `node-version: '22'`; `ffmpeg-smoke` не изменён.
- `scripts/check-package.py`: добавлена проверка наличия
  `web/static/settings.js` в установленном пакете; существующие проверки
  entry point/схем/`index.html` сохранены.
- `docs/development.md`: новый раздел «JavaScript settings tests» — Node.js 18+
  как предпосылка, `node --version`, `node --test tests/js/settings.test.js`,
  `python -m pytest -m 'not ffmpeg'` включает pytest-обёртку, `setup-node@v4`
  (Node 22) в CI, явное падение при отсутствии Node (не skip), проверенная версия
  локального окружения Node v24.15.0 (Node 24); абзац CI дополнен `setup-node`.
- `docs/installation.md`: в описании установщиков (`--profile dev`/`-Profile dev`)
  и в разделе ручной dev-установки зафиксированы Node.js 18+ как предпосылка,
  команда `node --test tests/js/settings.test.js`, предупреждение, что установщики
  Node.js не устанавливают, и поведение при отсутствии Node (явная ошибка).
- `index.html`, `app.js`, `web/app.py`, CSP, схемы, `pyproject.toml`/`MANIFEST.in`,
  `web/jobs.py` не изменялись; интеграция модуля — в t06. Git commit не делался.

## Команды и результаты

- `node --check src/acoustic_sync/web/static/settings.js` → exit 0;
  `node --check tests/js/settings.test.js` → exit 0.
- `node --version` → `v24.15.0`.
- `node --test tests/js/settings.test.js` → `tests 18, pass 18, fail 0` (exit 0).
- `.venv/bin/python -m pytest tests/unit/test_web_settings_js.py tests/unit/test_web.py -q`
  → `40 passed, 1 warning` (exit 0; 39 test_web + 1 обёртка; предупреждение
  Starlette/AnyIO — существующее).
- `.venv/bin/python -m pytest -m 'not ffmpeg' -q` → `287 passed, 1 deselected,
  1 warning, 28 subtests passed` (exit 0).
- Проверка отказного поведения обёртки: `PATH=/usr/bin:/bin` (node отсутствует) →
  тест падает `Failed: Node.js 18+ is required ... 'node' was not found on PATH`
  (не skip); подставной `node` с `v16.20.0` → падает
  `Failed: Node.js 18+ is required ... found v16.20.0` (не skip). Временные
  PATH-каталоги удалены.
- `.venv/bin/python scripts/check-package.py` (editable-установка) → `Installed
  acoustic-sync 0.1.0: entry point, 2 schemas and web assets present` (exit 0).
- `git diff --check` → без замечаний.

## Отклонения/риски

- Отклонений от разрешённого набора файлов нет; посторонние модули/документы не
  менялись.
- `validateForm` трактует числовое значение как целое по значению
  (`Number(...)` + `Number.isInteger`): `"8.0"`/`"1e3"` проходят как 8/1000
  (браузерный `step="1"` также считает их допустимыми, а `convertNumericFields`
  отправляет целое число), при этом `8.5`, `4.5`, `abc`, пустое и значения вне
  `min`/`max` отклоняются. Если требуется отвергать десятичную запись `4.0` на
  клиенте, это уточнение контракта (сейчас не требуется AC-17/5.7).
- Node-тест локально выполнен только на Node 24.15.0; совместимость с Node 18
  обеспечена использованием только `node:test`/`node:assert/strict`/`fs`/`path` и
  базового синтаксиса, но фактический прогон на Node 18 в этом окружении не
  выполнялся (CI ставит Node 22).
- Полный pytest без Node.js 18+ падает по замыслу (обёртка не делает skip);
  это описано в `docs/development.md` и `docs/installation.md`.
