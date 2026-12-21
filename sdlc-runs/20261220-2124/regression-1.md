# regression-1 — итоговая регрессия всего решения (этап 5)

Режим: итоговая проверка всего проекта против утверждённой `spec-v5.md`
(R-001…R-021, AC-01…AC-21), `plan.md`, отчётов t01–t09 (включая `t09-qa-1.md`),
текущего diff, тестов и документации.

## Итог

Серьёзных находок нет. Решение соответствует spec-v5 и плану: все AC-01…AC-21
подтверждены тестами, сохранёнными контрольными прогонами и чтением кода/документов;
новых регрессий не обнаружено. Есть одна non-blocking minor — отсутствие автотестов
на `run_report` (R-012 п.12/AC-21), поведение при этом исправно и проверено вручную.

```json
{
  "seriousProblems": false,
  "score": 9,
  "summary": "Полная регрессия пройдена: pytest 292 passed + 28 subtests (1 deselected ffmpeg), Node 18/18, check-dependencies и check-distributions ok, артефакты t09 на месте (wheel/sdist от 23:36, settings.js в wheel и sdist, sdist содержит tests/js и новые тесты), pytest-обёртка падает без Node (не skip). Независимо перепроверены сохранённые результаты t08 (4/5/6/7/8/9/100000): skipped 0/169/303/382/407/414/432, verified 432/263/129/50/25/18/0, accepted 18 при 4–9 и 0 при 100000, groups 6 и unmatched 2 (20 при 100000), sums anchor_positions 2321→326 и verification_windows 449→277 при 8, 4 сдвига (6792704/-1187328/2002944/1230336, кратны 512), reason media-18/19 = insufficient_evidence при 7–9 и weak_local_verification при 4–6, при 4 полное совпадение с эталоном, при 5–9 verified и accepted записи совпадают с эталоном, при 9 7 записей support=8 стали пропущенными; config.min_support и statistics.skipped_low_support_candidates согласованы во всех 7 документах, validate=ok (по t08 и t09-qa). Документация (9 файлов + README) согласована с фактическими замерами, исторические числа помечены; Node 18+ prereq, setup-node@v4 перед pytest, JS/localStorage и UI/server-side проверки на месте. R-014: запрещённые модули без diff, web/app.py и web/jobs.py изменены только в разрешённой области, новых эндпоинтов/параметров/npm нет, HEAD ba26168 без новых коммитов; WAV/манифест/эталон не изменены (sha256 эталона d7810e38…91749f). Новые тесты падают на исходной ревизии (воспроизведено). Minor t02/t07/t08 закрыты. Единственная minor: нет автотестов на run_report.config.min_support и чтение старого run_report веб-слоем/snapshot, хотя старое поведение исправно (проверено вручную).",
  "problems": [
    "minor: R-012 п.12, AC-21 — в tests/ нет ни одного упоминания run_report: не покрыты запись run_report.config.min_support (pipeline.py:60 asdict(config)) и чтение старого run_report без config.min_support через JobManager.snapshot/веб-слой. Поведение исправно (ручная проверка: snapshot со старым run_report без config.min_support возвращает report без ошибок; старый job без min_support исполняется с --min-support 8), риск низкий; желательно добавить тест в tests/unit/test_web.py или test_min_support.py."
  ]
}
```

## Запуски (независимо, 2026-12-20)

| Команда | Результат |
| --- | --- |
| `.venv/bin/python -m pytest -m 'not ffmpeg' -q` | `292 passed, 1 deselected, 1 warning, 28 subtests passed` (10.49 s), exit 0 |
| `node --test tests/js/settings.test.js` (Node v24.15.0) | tests 18, pass 18, fail 0, exit 0 |
| `.venv/bin/python scripts/check-dependencies.py` | runtime 8 / web 20 / dev 34 / build 6, closures OK, exit 0 |
| `.venv/bin/python scripts/check-distributions.py` | sdist содержит docs/installers/locks/tests/assets; wheel — только пакет и metadata, exit 0 |
| `PATH=/nonexistent .venv/bin/python -m pytest tests/unit/test_web_settings_js.py -q` | `1 failed` с сообщением «Node.js 18+ is required … is not skipped» (не skip) |
| `.venv/bin/python -m pytest tests/unit/test_web_settings_js.py -q` | `1 passed` |
| `pytest --collect-only -m 'not ffmpeg'` | 292/293 (1 deselected), новые тесты в наборе |
| Временный worktree на HEAD `ba26168` + новые тесты | collection errors (ImportError `DEFAULT_MIN_SUPPORT`) — новый тест падает на исходной ревизии |
| Ручная проверка JobManager | старый status.json/run_report без min_support: snapshot ok, `_run` передаёт `--min-support 8`, status.json не переписан полем |

Артефакты t09: `dist/acoustic_sync-0.1.0-py3-none-any.whl` и `.tar.gz` от 23:36;
в wheel присутствуют `web/static/{app.js,index.html,settings.js,style.css}`; sdist
содержит `settings.js`, `tests/js/settings.test.js`, `test_cli.py`,
`test_min_support.py`, `test_web_settings_js.py`.

## Независимая проверка контрольных данных t08

Скриптом по `results/e2_parallel_filetmp/sync_map.json` и `results/skip_weak_after_*.json`:

| min_support | cfg | skipped (==verification_skipped) | verified | accepted | groups | unmatched | pos (verified) | windows (verified) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 4 | 4 | 0 | 432 | 18 | 6 | 2 | 2321 | 449 |
| 5 | 5 | 169 | 263 | 18 | 6 | 2 | 1645 | 388 |
| 6 | 6 | 303 | 129 | 18 | 6 | 2 | 975 | 324 |
| 7 | 7 | 382 | 50 | 18 | 6 | 2 | 501 | 294 |
| 8 | 8 | 407 | 25 | 18 | 6 | 2 | 326 | 277 |
| 9 | 9 | 414 | 18 | 18 | 6 | 2 | 270 | 270 |
| 100000 | 100000 | 432 | 0 | 0 | 0 | 20 | 0 | 0 |

Дополнительно: порядок/ключи 432 записей при 8 совпадают с эталоном; 25 проверенных
и 18 принятых при 5–9 совпадают с эталоном полностью; при 4 `matches`, `groups`,
`aligned_clips`, `master_tracks`, `unmatched_clips`, `media`, `warnings` равны
эталону; при 8 изменены ровно 4 сдвига (`media-8→0` 6792704, `media-9→4` −1187328,
`media-15→3` 2002944, `media-18→4` 1230336; все кратны 512); `media-18`/`media-19`
reason `insufficient_evidence` при 7–9 и `weak_local_verification` при 4–6; при 9
7 записей с `support=8` перешли в пропущенные. Всё совпадает с `docs/development.md`,
`docs/validation-report.md` и json из t08-impl-1.

## R-014 / границы

- `git log -1`: `ba26168`, новых коммитов нет; `git worktree list` — только основной каталог.
- `git diff --name-only`: `.github/workflows/ci.yml` (только `setup-node@v4` Node 22 в
  job `test` до pytest), README, 9 docs, `scripts/check-package.py` (только assert
  `settings.js`), `cli.py`, `config.py`, `matching/{confidence,engine,tasks}.py`,
  `web/{app,jobs}.py`, `web/static/{app.js,index.html}`, 3 существующих теста.
- Новые файлы: `web/static/settings.js`, `tests/js/settings.test.js`,
  `tests/unit/{test_cli,test_min_support,test_web_settings_js}.py`, `sdlc-runs/`.
- Запрещённые модули (`candidates.py`, `refinement.py`, `alignment_graph.py`, схемы,
  экспорт, cache) — без diff. `web/app.py`: только allowlist `settings.js` (плюс
  импорт констант и `JobRequest.min_support` со strict before-validator 4–100000);
  `web/jobs.py`: только `dict(values)+setdefault` в `submit` и `job.get(...)` в `_run`.
- Исходники не тронуты: эталон sha256 `d7810e38…91749f` (mtime 20:10), манифест
  2026-12-10 18:57:34 / 18873 байт, 20 WAV от 2026-12-10; результаты t08 в `results/`
  untracked.
- Существующие тесты не удалены/не ослаблены: в `test_web.py` убраны импорт
  `create_app` (заменён на импорт `STATIC, create_app`), строка фикстуры
  `request_values` (дополнена `min_support: 8`) и старое утверждение подсказки
  (заменено полным текстом + полной сверкой CSP); в `test_contracts.py`/`test_extraction.py`
  только добавления.

## Чек-лист AC-01…AC-21

- AC-01 — pass: Config/CLI/`confidence()`/`match_reference` границы 4/5, 7/8, 8/9,
  подмена `refine`, единый источник (`test_contracts.py`, `test_cli.py`, `test_min_support.py`).
- AC-02 — pass: `alternative_support`/uniqueness/confidence на контроле подтверждены
  сохранёнными прогонами и сверкой t08; смена порога не меняет поля кандидатов.
- AC-03 — pass: форма пропущенной записи и наборы 407/414/169/0/432 подтверждены
  тестами и данными; `validate` проходит.
- AC-04 — pass: счётчик 0/169/303/382/407/414/432, равен `verification_skipped`,
  0 без слабых, независимость от workers, проверенные `insufficient_evidence` не
  считаются — тесты + данные.
- AC-05 — pass: порядок/поля 432 записей, 25 проверенных и 18 принятых = эталон,
  403 сдвига сохранены, 4 заменены на голосованные, группы/aligned/master/unmatched
  совпадают, при 4 полное совпадение — проверено по JSON.
- AC-06 — pass: `align()` без diff, reason media-18/19 по правилу, 100000 → 20
  unmatched, описано в usage/matching.
- AC-07 — pass: все перечисленные краевые случаи покрыты `test_min_support.py`.
- AC-08 — pass: workers 1/2, кэш/порог, schema_version 1.0, `validate`, старый
  sync_map, старый API-запрос, старые localStorage-настройки (Node), config.min_support
  в sync_map, accepted_matches=18 в сохранённом прогоне, json-contracts фиксирует
  неаддитивность (строка «not additive»). run_report — см. minor.
- AC-09 — pass: все 9 docs + README обновлены, утверждения о 8/проверке/ручном JS и
  старые числа помечены; Node 18+ и setup-node описаны.
- AC-10 — pass: полный прогон зелёный, новые тесты есть, существующие не ослаблены,
  падение на исходной ревизии воспроизведено.
- AC-11 — pass: development.md содержит команду, окружение, до/после 407/25,
  326/277, 18/6/2, тайминги, прогоны 4–9/100000, оговорку о нефункциональности
  процентного гейта (фактические числа совпали с JSON).
- AC-12 — pass: аудит R-014 выше.
- AC-13 — pass: `Config` default/границы/строгий int/сообщение/сериализация —
  `test_contracts.py`.
- AC-14 — pass: `test_cli.py` (default/help/коды 1 и 2/без артефактов/доходит до Config).
- AC-15 — pass: `test_web.py` (201/422, snapshot/status.json/команда/прямой submit/
  старый job), ручная проверка команды `--min-support 8` для старой записи.
- AC-16 — pass: разметка/подсказки/novalidate/порядок скриптов/allowlist/CSP/
  статические проверки JS — `test_web.py`; тексты совпадают со spec-v5 5.4 дословно.
- AC-17 — pass: Node-тест 18/18 (save/restore v1, старое без поля → 8,
  convertNumericFields, битый JSON/storage, версии, validateForm диапазоны/пустое/
  нечисловое с сообщением Min support 4–100000); обёртка падает без Node (не skip).
- AC-18 — pass: таблица 5.5 подтверждена по сохранённым JSON; при 9 7 записей
  support=8 пропущены, 18 принятых = эталон; при 4 = эталон.
- AC-19 — pass: settings.js существует, грузится в Node без DOM, экспортирует
  `AcousticSyncSettings`, без своих default/границ в контексте min_support, в
  package-data/check-package/sdist/wheel, `/static/settings.js` 200, прочие 404,
  CSP не изменён.
- AC-20 — pass: Node 18+ prereq в CI (`setup-node@v4` до pytest) и в
  development.md/installation.md, Node-тест и обёртка в полном прогоне, версия Node
  окружения зафиксирована (24.15.0).
- AC-21 — pass (с minor): extract с min_support=9 в manifest, старый манифест без
  config, старый sync_map, старая job-запись, `request_values` обновлена — тесты;
  чтение старого `run_report` веб-слоем проверено вручную, автотеста нет (minor).

## Закрытие прежних замечаний

- t02 (2 minor): workers-тест с ненулевым skipped, проверенный `insufficient_evidence`
  с малым span — закрыты (видны в `test_min_support.py`).
- t07 (3 minor): json-contracts условная структура evidence, формулировки
  requirements/matching, перечень statistics в usage — закрыты.
- t08 (1 minor): premiere-validation 181 помечено «before the change» + текущие 292.
- t09 (1 minor): остаётся (см. findings).

## Что не удалось проверить

- FFmpeg-помеченный интеграционный тест (`1 deselected`) и реальные медиа/Premiere не
  запускались; проверка XML/audio — вне обязательного прогона.
- CI-матрица 3 OS × 2 Python не запускалась (локально Python 3.14.4, Node 24).
- Контрольные прогоны t08 повторно не выполнялись (не требуются планом; проверены
  сохранённые JSON и неизменность входа/эталона).
- Установка wheel с зависимостями из сети не выполнялась; установка wheel `--no-deps`
  вне checkout и `check-package.py` подтверждены t09-qa, наличие assets проверено по
  wheel/sdist.

## Extra reading

Сверх ориентира прочитаны: `web/jobs.py` целиком (для проверки совместимости старых
job-записей и `_run`), `web/static/app.js` и `settings.js` целиком (UI-логика и
валидация), `pipeline.py` (запись `run_report.config`), фрагменты
`docs/{json-contracts,development,requirements,matching,usage,premiere-validation}.md`,
`tests/js/settings.test.js` (список тестов), `tests/unit/test_web_settings_js.py`.
