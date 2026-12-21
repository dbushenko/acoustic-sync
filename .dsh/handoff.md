**Goal**

Получить измеримое ускорение этапа сопоставления (`matching`) без изменения принятых сдвигов, групп и состава `unmatched_clips`.

Критерии готовности:
- на контрольном наборе `results/t11/e2/manifest.json` (20 WAV, `--workers 8`, `--no-fingerprint-cache`, `--fps 25`, `--min-overlap 1.0`, `--confidence-threshold 70`, `--sample-rate 22050`) `matching_seconds` заметно ниже исходных 276.406 с;
- принятые 18 совпадений, 6 групп и 2 unmatched сохраняются;
- полный набор тестов, Node-тест, сборка и упаковка зелёные;
- изменение отражено в документации и подтверждено замером.

Текущий статус: шаг «не запускать локальную FFT-проверку для `support < min_support`» реализован и принят, но **цель по скорости не достигнута**. Это не тот bottleneck.

**State**

- Ветка: `master`; HEAD: `ba26168`. Коммитов нет, все изменения лежат в рабочем дереве. Каталог `sdlc-runs/` не отслеживается git.
- Реализовано через `/sdlc-dev`: отсев кандидатов с `support < min_support` до `refine()`, единый порог в `confidence()`, настраиваемый `min_support` (по умолчанию 8, диапазон 4–100000), статистика `skipped_low_support_candidates`, диагностические записи пропущенных кандидатов.
- `min_support` проходит через `Config`, CLI `--min-support`, Web API, `JobManager`, манифест, `sync_map` и `run_report`. HTML/JS: поле **Min support**, видимые подсказки, `novalidate`, клиентская валидация, localStorage. Логика настроек вынесена в `src/acoustic_sync/web/static/settings.js`.
- Добавлены обязательные JS-тесты (`tests/js/settings.test.js`, `tests/unit/test_web_settings_js.py`), Node 18+ как dev-предпосылка и `actions/setup-node@v4` в CI (Node 22).
- При `min_support=8` на контроле: пропущено 407, проверено 25, запланировано 326 `anchor_positions`, 277 `verification_windows`, принято 18, групп 6, unmatched 2. У 4 ранее слабых кандидатов сдвиги стали голосованными; у `media-18`/`media-19` в `unmatched_clips` `reason` изменился на `insufficient_evidence`. Это ожидаемые диагностические изменения.
- Не реализованы и отложены: временные окна по датам/именам, эпохи и сбросы часов, калибровка по акустическим якорям.

Изменённые файлы (tracked):
- `.github/workflows/ci.yml`, `README.md`;
- `docs/architecture.md`, `development.md`, `installation.md`, `json-contracts.md`, `matching.md`, `premiere-validation.md`, `requirements.md`, `usage.md`, `validation-report.md`;
- `scripts/check-package.py`;
- `src/acoustic_sync/cli.py`, `config.py`, `matching/confidence.py`, `matching/engine.py`, `matching/tasks.py`;
- `src/acoustic_sync/web/app.py`, `web/jobs.py`, `web/static/app.js`, `web/static/index.html`;
- `tests/unit/test_contracts.py`, `test_extraction.py`, `test_web.py`.

Новые файлы:
- `src/acoustic_sync/web/static/settings.js`;
- `tests/js/settings.test.js` (каталог `tests/js/`), `tests/unit/test_cli.py`, `test_min_support.py`, `test_web_settings_js.py`;
- артефакты SDLC: `sdlc-runs/20261220-2124/` (`spec-v5.md`, `plan.md`, отчёты `t01`–`t09`, `regression-1.md`, `solution.md`);
- результаты контрольных прогонов (вне git): `results/skip_weak_after_{4,5,6,7,8,9,100000}.json/.log`, `results/t08_compare_report.json`, `results/t08_compare.py`.

Известное мелкое ограничение: нет автотестов на `run_report.config.min_support` и чтение старого `run_report` веб-слоем; поведение проверено вручную. FFmpeg-интеграция, реальные медиа, Premiere, CI-матрица и ручная браузерная проверка не запускались. Установка wheel с зависимостями из сети не завершена; wheel проверен с `--no-deps`.

**Attempts & Failures**

- Гипотеза была: основное время уходит в локальную FFT-проверку `refine()`, поэтому отсев 407 слабых кандидатов даст резкое ускорение. Она **не подтвердилась**.
  - До: `matching_seconds=276.406`, `verification_seconds=229.286`.
  - После при `min_support=8`: `matching_seconds=278.217`, `verification_seconds=229.350`.
  - Объём работы уменьшился (проверок 432→25, `anchor_positions` 2321→326, `verification_windows` 449→277), но wall-clock не изменился.
  - Причина: `verification_seconds` включает SQL-поиск кандидатов в `matching/candidates.py`; он доминирует. При `min_support=100000` не выполнено ни одного `refine()`, но этап всё равно занял `verification_seconds=201.283` с. Основной рычаг — оптимизация SQL-запроса/индексов `candidates()`, а не `refine()`.
- Первый прогон `min_support=100000` в t08 был внешне прерван (в timeline `START` без `END`); чистый повторный прогон завершён успешно.
- Установка зависимостей wheel из PyPI в отдельное окружение не завершилась из-за медленной сети; проверка выполнена установкой wheel с `--no-deps` и отдельной проверкой зависимостей.
- Идея узких окон по датам и эпохам часов обсуждалась, но не реализовывалась: у рекордера возможны сбросы времени (например, на 2021 год) и накопленный дрейф, поэтому для неё нужна отдельная калибровка локальных шкал. Это не проверялось.

**Verification**

- `.venv/bin/python -m pytest -m 'not ffmpeg' -q` → **292 passed, 28 subtests passed, 1 deselected** (FFmpeg-маркированный тест).
- `node --test tests/js/settings.test.js` → **18/18** (Node 24.15.0).
- `tests/unit/test_web_settings_js.py` → passes; при отсутствии Node или версии <18 падает явно, не skip.
- Новые тесты падают на исходной ревизии `ba26168` (проверено в отдельном worktree): `min_support`/Config, матчинг и JS-тесты.
- `scripts/check-dependencies.py` → OK; `python -m build --no-isolation` и `scripts/check-distributions.py` → OK; `scripts/check-package.py` на установленном wheel → OK, `web/static/settings.js` входит в пакет; `acoustic-sync --help` работает.
- R-014 аудит пройден: `candidates.py`, `refinement.py`, `alignment_graph.py`, схемы, `contracts.py`, экспорт/таймлайн и формат кэша не изменялись; `web/app.py` изменён только на `JobRequest.min_support` и allowlist `settings.js`; `web/jobs.py` — только на `min_support`.
- Контрольные прогоны `min_support` 4/5/6/7/8/9/100000: skipped 0/169/303/382/407/414/432; проверено 432/263/129/50/25/18/0; принято 18 при 4–9 и 0 при 100000; группы 6 при 4–9 и 0 при 100000; unmatched 2 при 4–9 и 20 при 100000. При 4 результат совпадает с эталоном, кроме нового `config.min_support`, счётчика и таймингов. Все 7 результатов проходят `validate(sync_map)`.
- Итоговая независимая регрессия: `sdlc-runs/20261220-2124/regression-1.md` (0 серьёзных проблем, 1 minor про отсутствие тестов `run_report`).
- Не проверялись: FFmpeg-интеграция (1 deselected), реальные медиа, Premiere, CI-матрица 3 ОС × 2 Python, установка wheel с сетевыми зависимостями, реальный браузер.

**Next Step**

Первый шаг новой сессии: изолированно замерить и профилировать SQL-поиск кандидатов в `src/acoustic_sync/matching/candidates.py` на контрольном индекс/манифесте (pstats и `EXPLAIN QUERY PLAN` для JOIN `postings`/`stats`), отделив его от `refine()`. После подтверждения доли времени оптимизировать запрос/индексы `index.py` (например, покрывающий индекс, порядок JOIN или ограничение потока кандидатов), затем повторить те же 7 контрольных прогонов и сравнить с эталоном. Не начинать с окон по датам и эпох часов, пока не проверен SQL-поиск.
