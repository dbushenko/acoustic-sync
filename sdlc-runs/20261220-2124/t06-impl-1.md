# t06 — UI: Min support, подсказки, `novalidate`, localStorage и раздача модуля

## Что сделано

- `src/acoustic_sync/web/static/index.html`
  - В `<head>` подключены `/static/settings.js`, затем `/static/app.js` (оба `defer`);
    inline-скриптов нет.
  - `#job-form` получил `novalidate`; нативные `required`/`min`/`max`/`step` сохранены.
  - У Confidence добавлен `aria-describedby="threshold-hint"`, подсказка заменена на точный
    текст из 5.4 с `id="threshold-hint"` (видимый `span.hint`, не hidden/title).
  - В `.settings` перед Workers добавлено поле Min support: `label for="min-support"`,
    `input id="min-support" name="min_support" type="number" min="4" max="100000" step="1"
    value="8" required aria-describedby="min-support-hint"`, видимая подсказка
    `id="min-support-hint"` с точным текстом из 5.4.
  - `#form-error` уже имел `role="alert"`; поведение показа/скрытия не менялось.
- `src/acoustic_sync/web/static/app.js`
  - Доступ к storage: `globalThis.localStorage` внутри `try/catch`; при исключении `storage=null`.
  - При загрузке: `restoreSettings(form, storage)`; прежняя логика пресета сохранена:
    `settings.preset`/`settings.fields?.fps`, иначе fallback чтение `acoustic-sync.fps`
    (JSON.parse в `try/catch`, только через переданный storage).
  - `input`/`change` формы, смена пресета, `sourceOutputPath()` и выбор пути в picker вызывают
    `settingsApi.saveSettings(form, storage, $("fps-preset").value)` через тонкую обёртку
    `persistSettings()`; собственных save/restore/convert/validate функций нет.
  - Submit: `preventDefault`, `error("form-error", null)`, `validateForm(event.target)`;
    при ошибке — `error("form-error", message)` (textContent, `hidden=false`) и `return` до
    запроса токена/POST. При успехе — `convertNumericFields(fieldsFromForm(...))`, `trim()`
    `input_dir`/`output_xml`, затем существующий POST/рендер.
  - Убраны `new FormData`, собственная конвертация чисел и работа с ключом
    `acoustic-sync.settings`; `min_support` в `app.js` не упоминается (значение/границы — из HTML).
- `src/acoustic_sync/web/app.py`
  - Only allowlist: `{"app.js", "settings.js", "style.css"}`. CSP/security-заголовки и
    маршруты не менялись.
- `src/acoustic_sync/web/static/settings.js` — не изменялся (API t05 без дефектов интеграции).
- `src/acoustic_sync/web/static/style.css` — не изменялся (подсказка использует существующий
  `.hint`; 4 поля в `.settings` корректно переносятся).
- `tests/unit/test_web.py`
  - Обновлён `test_local_ui_and_required_security_headers` (не удалён): проверяет новый текст
    подсказки Confidence, полный CSP и `Cache-Control: no-store`.
  - Добавлены тесты: разметка Min support/подсказки/`novalidate`/уникальность id/порядок
    скриптов/отсутствие inline/eval; совпадение HTML-default и границ с
    `DEFAULT_MIN_SUPPORT`/`MIN_SUPPORT_MIN`/`MIN_SUPPORT_MAX`; allowlist статики
    (`settings.js`→200, `jobs.py`/`index.html`/`server.py`/`unknown.js`/encoded `..`→404),
    неизменность CSP и security-заголовков; статическая проверка `app.js` (использование API
    модуля, отсутствие дублей/ключа storage/`min_support`/своего `FormData`); связка
    `preventDefault` → очистка `#form-error` → `validateForm` → `error("form-error", message)`
    → `return` → `convertNumericFields(fieldsFromForm)` → `trim` → `POST /api/jobs`;
    отсутствие литералов 4/8/100000 и fallback `|| 8`/`?? 8` в строках контекста
    `min_support`/`min-support` в обоих JS; отсутствие `eval`/`new Function`.
  - Существующие проверки не ослаблены; Node-тест t05 не заменялся статикой.

## Команды и результаты

- `node --check src/acoustic_sync/web/static/app.js` → exit 0.
- `node --test tests/js/settings.test.js` → `tests 18, pass 18, fail 0` (exit 0).
- `.venv/bin/python -m pytest tests/unit/test_web.py tests/unit/test_web_settings_js.py -q`
  → `45 passed, 1 warning` (exit 0; предупреждение Starlette/AnyIO существующее).
- `.venv/bin/python -m pytest -m 'not ffmpeg' -q` → `292 passed, 1 deselected, 1 warning,
  28 subtests passed` (exit 0; базово в t05 было 287 passed).
- `git diff --check` → без замечаний. Git commit не делался.

## Отклонения/риски

- Отклонений от разрешённого набора файлов нет.
- Визуальная компоновка `.settings` (3 колонки) с четырьмя полями не менялась: поля
  переносятся на вторую строку; подсказки остаются видимыми. При желании в t07/полировке
  можно перевести сетку на 2 колонки, это не влияет на требования.
- Ручная браузерная проверка не выполнялась; localStorage-сценарии покрыты Node-тестом t05,
  интеграция/разметка — pytest-тестами.
