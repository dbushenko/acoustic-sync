# Итоговое описание решения

Документ описывает результат этапа 6 (итоговая документация) по утверждённой
спецификации [`spec-v5.md`](spec-v5.md) и плану [`plan.md`](plan.md). Реализация
выполнена подзадачами t01–t09, проверена независимой регрессией
[`regression-1.md`](regression-1.md). Код, тесты и документация проекта в рамках
этого этапа не изменялись — создан только этот файл.

## 1. Что реализовано

Задача — отсекать слабые кандидаты до дорогой локальной проверки и сделать порог
`support` настраиваемым во всех интерфейсах, не меняя поведение принятых
совпадений на контрольном наборе. Сводка по изменениям:

- **Отсев до refine.** Кандидат со значением `support` меньше `min_support`
  больше не проходит локальную FFT-проверку: в `matching/tasks.py::match_reference`
  он сразу записывается как пропущенный (`verification_skipped=true`,
  `accepted=false`, `confidence=0.0`, `reason=insufficient_evidence`,
  голосованный сдвиг без уточнения) и не может быть принят. Сам поиск кандидатов
  (`candidates.py`), `refinement.py` и граф выравнивания не изменялись.
- **Единый порог.** Гейт `support` в `matching/confidence.py::confidence()`
  берёт то же значение `min_support` (параметр, по умолчанию 8), что и отсев;
  литерал `8` удалён, других источников порога нет.
- **Настраиваемый `min_support`.** Целое число от 4 до 100000, по умолчанию 8.
  Определено один раз в `config.py` (`DEFAULT_MIN_SUPPORT`, `MIN_SUPPORT_MIN`,
  `MIN_SUPPORT_MAX`, поле `Config.min_support`), строгая проверка типа и диапазона
  без молчаливого приведения (float, bool, строка, `None` и значения вне
  диапазона отклоняются).
  - **CLI:** опция `--min-support` у `run`, `extract` и `match`; `extract` только
    записывает значение в `config` манифеста, `match` применяет его к готовому
    манифесту (можно сменить порог без повторного извлечения). Нецелое — код 2
    (argparse), вне диапазона — код 1 до запуска стадий и без создания файлов.
  - **Web API:** поле `JobRequest.min_support` (строгий валидатор, HTTP 422 без
    создания job), значение хранится в job и передаётся в команду запуска; старые
    job-записи без поля продолжают работать с порогом 8.
  - **Web UI:** поле **Min support** в форме (подпись, видимая подсказка,
    `aria-describedby`, `min`/`max`/`step`), `novalidate` и проверка до отправки с
    сообщением в `#form-error`; значения сохраняются в localStorage
    (`acoustic-sync.settings`, версия 1) и восстанавливаются, старые сохранённые
    настройки без поля оставляют значение по умолчанию 8.
- **Подсказки и валидация настроек.** Логика сохранения/восстановления,
  числового преобразования и проверки формы вынесена в отдельный модуль без
  зависимостей — `web/static/settings.js` (`globalThis.AcousticSyncSettings`).
  Подсказки к **Confidence** и **Min support** видны в форме на английском, как
  остальные подписи; браузерный код не дублирует значения по умолчанию и границы.
- **Статистика.** В `sync_map.statistics` добавлен всегда присутствующий счётчик
  `skipped_low_support_candidates` — число кандидатов, пропущенных из-за
  `support < min_support` (включая 0). `config.min_support` записывается в
  манифест и `sync_map`/`run_report` как аддитивное поле.
- **Диагностические изменения.** У пропущенных кандидатов сохраняются поля
  кандидата, но нет полей проверки и `score_components`; причина у них —
  `insufficient_evidence`. Это меняет вид части прежних записей, а на контрольном
  наборе — четыре сдвига (у кандидатов, ранее отклонённых по
  `clock_drift_or_inconsistent_offset`, теперь голосованный сдвиг, кратный 512).
- **Тесты.** Добавлены `tests/unit/test_min_support.py`, `test_cli.py`,
  `test_web_settings_js.py`, обязательный Node-тест `tests/js/settings.test.js`
  (18 проверок), расширены `test_contracts.py` и `test_web.py`. Существующие тесты
  не удалены и не ослаблены.
- **CI и упаковка.** В CI перед pytest установлен Node.js 22
  (`actions/setup-node@v4`); `settings.js` входит в package-data и проверяется
  `scripts/check-package.py`, sdist/wheel содержат статические файлы и тесты.
- **Документация.** Обновлены 9 файлов `docs/` и `README.md`: поведение порога,
  CLI, Web API/UI, json-контракты, результаты контрольных прогонов, число тестов,
  предпосылка Node.js 18+.

## 2. Структура проекта и ключевые файлы

- `src/acoustic_sync/config.py` — `Config`, константы и границы `min_support`,
  `to_dict()` (порог попадает в манифест и `run_report`).
- `src/acoustic_sync/cli.py` — разбор аргументов, опция `--min-support`, передача
  в `Config`; коды возврата.
- `src/acoustic_sync/matching/confidence.py` — гейт `support` и итоговая оценка.
- `src/acoustic_sync/matching/tasks.py` — отсев до `refine()`, форма пропущенной
  записи.
- `src/acoustic_sync/matching/engine.py` — сборка статистики, включая
  `skipped_low_support_candidates`.
- `src/acoustic_sync/pipeline.py` — запись `run_report` (вместе с `config`).
- `src/acoustic_sync/web/app.py` — HTTP API: `JobRequest.min_support` и выдача
  `settings.js` из allowlist статики; CSP не менялся.
- `src/acoustic_sync/web/jobs.py` — хранение `min_support` в job и аргумент
  команды запуска; fallback 8 для старых записей.
- `src/acoustic_sync/web/static/index.html`, `app.js`, `settings.js` — форма,
  подсказки, сохранение настроек, валидация; `style.css` без изменений.
- `tests/unit/` — Python-тесты (`test_contracts.py`, `test_cli.py`,
  `test_min_support.py`, `test_web.py`, `test_web_settings_js.py` и др.).
- `tests/js/settings.test.js` — Node-тест модуля настроек (без npm и сети).
- `scripts/` — `install.*`, `run-web.*`, `check-dependencies.py`,
  `check-distributions.py`, `check-package.py`, `smoke-ffmpeg.py`.
- `.github/workflows/ci.yml` — сборка, проверки и тесты, включая Node.

## 3. Установка, запуск и использование

### 3.1 Установка

Обычная установка (нужен интернет):

- **Windows:** двойной клик по `install.bat`.
- **macOS / Linux:** `bash install.sh` (на macOS предварительно Homebrew; на
  Linux — `apt` и Python 3.12+).

Установщик ставит Python (если нужно), FFmpeg/ffprobe и библиотеки для CLI и UI.

Для разработки и полного набора тестов нужен **Node.js 18+** на `PATH`; установщик
его не ставит. Профиль разработчика:
`bash scripts/install.sh --profile dev` (PowerShell:
`.\scripts\install.ps1 -Profile dev`) или вручную:

```bash
python -m pip install -r requirements/dev.txt
python -m pip install --no-deps --no-build-isolation -e '.[web,dev]'
python -m pip check
```

### 3.2 Запуск web-интерфейса

- **Windows:** `run-web.bat` (порт по умолчанию 8765, состояние в
  `results/web-state`).
- **macOS / Linux:** `bash run-web.sh` или `bash scripts/run-web.sh 8765`.

Браузер открывается автоматически; если нет — откройте
`http://127.0.0.1:8765`. Окно запуска не закрывайте, остановка — `Ctrl+C`.
Другой порт: `run-web.sh 9000` / `run-web.bat -Port 9000`; каталог состояния:
`--state-dir` / `-StateDir`; без открытия браузера: `--no-browser` / `-NoBrowser`.
Сервер слушает localhost, пути в форме — это пути на машине сервера.

### 3.3 Работа в интерфейсе

1. Выберите **Source folder** кнопкой **Browse**.
2. **Output XML path** заполнится как `timeline.xml` в этой папке; при
   необходимости измените путь или имя.
3. Выберите **Frame rate** (для точного значения — **Custom**).
4. Оставьте **Confidence** 70 и **Min support** 8 или измените их. **Min support**
   — целое от 4 до 100000: число согласованных опорных позиций (аудио-ориентиров)
   за кандидатным сдвигом. Кандидаты с меньшим support пропускают локальную
   проверку и не принимаются. Выше порог — строже отбор, но можно пропустить
   тихие, шумные или короткие записи; ниже — проверяется больше кандидатов, выше
   риск ложных совпадений и длительность обработки. **Workers** по умолчанию —
   число ядер (до 8).
5. Нажмите **Start sync** и дождитесь завершения. При ошибке валидации форму не
   отправят, а сообщение с именем поля и диапазоном появится над формой.
6. Импортируйте полученный `timeline.xml` в Premiere: **File → Import**.

Пути и настройки, включая **Min support**, сохраняются в браузере при каждом
изменении и восстанавливаются при следующем открытии. Очистка хранилища браузера
возвращает значения по умолчанию (для **Min support** — 8). Невалидное
сохранённое значение восстанавливается как есть и блокируется проверкой формы. При
недоступном хранилище форма продолжает работать.

### 3.4 CLI

```bash
acoustic-sync run --input_dir /path/to/media --output_xml ./output/synced.xml \
  --fps 25 --confidence-threshold 70 --min-support 8 --workers 8
```

Опция `--min-support` действует для `run`, `extract` и `match`. Пример со
сменой порога без повторного извлечения:

```bash
acoustic-sync match --manifest output/media_manifest.json \
  --sync_map output/sync_map.json --min-support 9
```

`extract` записывает порог только в манифест и не меняет извлечение. Значение не
обрезается молча: строка/дробное число дают код 2, значение вне 4–100000 — код 1
до старта обработки, файлы не создаются. Полный список опций — `acoustic-sync
--help` и `docs/usage.md`.

## 4. Проверка и сборка

Локальные команды (в активированном venv или через `.venv/bin/python`):

```bash
# Python-тесты (FFmpeg-тест исключён, как в CI)
python -m pytest -m 'not ffmpeg'

# Node-тест модуля настроек напрямую (нужен Node.js 18+)
node --version
node --test tests/js/settings.test.js

# Тот же Node-тест через pytest-обёртку (входит в полный прогон)
python -m pytest tests/unit/test_web_settings_js.py -q

# Проверка зависимостей и сборка пакета
python scripts/check-dependencies.py
python -m build --no-isolation
python scripts/check-distributions.py
```

Проверка собранного wheel вне checkout выполняется через `scripts/check-package.py`
(entry point, схемы, веб-ассеты). В CI те же шаги выполняются для 3 ОС × 2 версий
Python, с установкой Node 22 перед pytest.

Если Node.js отсутствует или старше 18, pytest-обёртка **падает** с явным
сообщением, а не пропускает тест. Установщики программы Node.js не ставят.

Фактические результаты (2026-12-20, независимо подтверждено регрессией):

| Проверка | Результат |
| --- | --- |
| `pytest -m 'not ffmpeg' -q` | 292 passed, 28 subtests passed, 1 deselected (`ffmpeg`), 1 warning |
| `node --test tests/js/settings.test.js` (Node 24.15.0) | 18 tests, 18 pass, 0 fail |
| `scripts/check-dependencies.py` | профили runtime 8 / web 20 / dev 34 / build 6, closures OK |
| `scripts/check-distributions.py` | sdist полный, wheel — только пакет и metadata |
| `check-package.py` на установленном wheel | entry point, 2 схемы и веб-ассеты на месте |

## 5. Контрольные прогоны t08 (20 источников, `--workers 8`)

Один и тот же вход, эталон — сохранённый до изменения `sync_map`. `match` при
каждом пороге возвращал код 2 из-за несопоставленных клипов (это нормально).
«Проверено» — записи без `verification_skipped`.

| `min_support` | Пропущено | Проверено | Принято | Групп | Unmatched | Σ `anchor_positions` (проверено) | Σ `verification_windows` (проверено) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 4 | 0 | 432 | 18 | 6 | 2 | 2321 | 449 |
| 5 | 169 | 263 | 18 | 6 | 2 | 1645 | 388 |
| 6 | 303 | 129 | 18 | 6 | 2 | 975 | 324 |
| 7 | 382 | 50 | 18 | 6 | 2 | 501 | 294 |
| **8 (по умолчанию)** | **407** | **25** | **18** | **6** | **2** | **326** | **277** |
| 9 | 414 | 18 | 18 | 6 | 2 | 270 | 270 |
| 100000 | 432 | 0 | 0 | 0 | 20 | 0 | 0 |

Дополнительно: счётчик `statistics.skipped_low_support_candidates` равен числу
пропущенных записей (0/169/303/382/407/414/432) во всех прогонах;
`config.min_support` равен запрошенному; все выходы проходят `validate`.
При 4 результат совпадает с эталоном полностью, при 5–9 принятые 18 совпадений и
группы/выравнивание совпадают; при 8 проверенных 25, из них 18 принятых и 7
слабых (`support=8`). Изменены четыре сдвига (`media-8→0`, `media-9→4`,
`media-15→3`, `media-18→4`) — все кратны 512; причина unmatched у `media-18` и
`media-19` равна `insufficient_evidence` при 7–9 и `weak_local_verification` при
4–6. При 9 семь записей с `support=8` стали пропущенными, при 100000 не
проверяется ни один кандидат.

Важно: это единичный контрольный замер, а не воспроизводимый пакетный бенчмарк.
**Процент ускорения не заявляется** — на сохранённом наборе суммарное время
сопоставления при разных порогах различается незначительно (около 270–278 с);
данные показывают уменьшение объёма локальной проверки, а не гарантированное
ускорение.

## 6. Известные ограничения

- FFmpeg-интеграционный тест (`1 deselected`) и реальные медиа/Premiere не
  запускались в проверках этапа; интеграция с Premiere подтверждена только
  прежними ручными проверками и smoke-сценарием.
- CI-матрица 3 ОС × 2 Python локально не запускалась; локальное окружение —
  Python 3.14.4 и Node 24.15.0 (в CI Python 3.12/3.13 и Node 22).
- Установка wheel **с зависимостями из сети** не завершена из-за медленной
  загрузки PyPI; wheel проверен установкой `--no-deps` в отдельное окружение,
  зависимости закрыты в `.venv` через `check-dependencies.py`.
- Автотестов на `run_report.config.min_support` и чтение старого `run_report` веб-слоем
  нет (minor регрессии); поведение проверено вручную — старое поведение исправно.
- Для Node-тестов нужен Node.js 18+; установщики его не ставят.
- Диагностические изменения: у пропущенных записей другой набор полей `evidence`
  (нет проверки и `score_components`), а на контрольном наборе изменились 4
  сдвига — это ожидаемое следствие спецификации, а не регрессия.
- Контрольные прогоны t08 повторно не выполнялись регрессией; проверены
  сохранённые JSON и неизменность входа и эталона.
- Блокированных подзадач нет.

## 7. Артефакты

- Утверждённая спецификация: [`spec-v5.md`](spec-v5.md); ревью —
  [`spec-review-1.md`](spec-review-1.md) … `spec-review-5.md`.
- План и отчёты: [`plan.md`](plan.md), `t01-impl-1.md` … `t09-impl-1.md`,
  `t01-qa-1.md` … [`t09-qa-1.md`](t09-qa-1.md).
- Итоговая регрессия: [`regression-1.md`](regression-1.md).
- Прогоны t08: отчёт [`t08-impl-1.md`](t08-impl-1.md), QA
  [`t08-qa-1.md`](t08-qa-1.md); сохранённые результаты —
  `results/skip_weak_after_{4,5,6,7,8,9,100000}.json/.log`,
  `results/t08_compare_report.json` (вне версионного контроля).
- Документация проекта: [`docs/development.md`](../../docs/development.md),
  [`docs/usage.md`](../../docs/usage.md), [`docs/installation.md`](../../docs/installation.md),
  [`docs/matching.md`](../../docs/matching.md), [`docs/json-contracts.md`](../../docs/json-contracts.md),
  [`docs/validation-report.md`](../../docs/validation-report.md),
  [`README.md`](../../README.md).
