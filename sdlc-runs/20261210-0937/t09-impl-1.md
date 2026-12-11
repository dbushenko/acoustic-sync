# t09 — реализация (impl-1)

## Что сделано

1. **CLI (`src/acoustic_sync/cli.py`)** — в `_common()` добавлены флаги для processing-команд
   (`run`/`extract`/`match`): `--asr-mode {off,faster-whisper}` (дефолт `faster-whisper` —
   A-9: текстовый этап вкл; `off` воспроизводит прежний чисто акустический путь), `--asr-model`
   (дефолт `small`), `--asr-device` (дефолт `cpu`), `--asr-language` (дефолт `auto`),
   `--min-similarity` / алиас `--min_similarity` (дефолт 0.8), `--acoustic-fallback` /
   `--acoustic_fallback` (дефолт выкл), `--cache-dir`, `--cache-limit-bytes`, `--no-cache`.
   В `main()` значения пробрасываются в `Config` (валидация в config.py уже есть, t01);
   `cache_dir`/`cache_limit_bytes` передаются только при явном задании, иначе дефолты Config.
   Обратная совместимость: существующие флаги не тронуты, дефолты новых совпадают с
   дефолтами `Config`, дефолтный вызов `run` выполняет все три этапа.
2. **Веб-UI** — `web/app.py`: в `JobRequest` добавлены `acoustic_fallback: bool = False` (R-031)
   и `min_similarity: float = Field(default=0.8, ge=0, le=1)` (R-032; нечисловые/NaN/вне
   диапазона отклоняются с 422). `web/jobs.py::_run` передаёт в подпроцесс
   `--min-similarity` (и `--acoustic-fallback` при включении); старые status.json без новых
   полей читаются через `.get` с теми же дефолтами. `static/index.html`: в форму добавлены
   чекбокс «Also search unmatched sources acoustically» (выключен по умолчанию) и числовое
   поле Min similarity (0..1, шаг 0.01, value 0.8). `static/app.js`: при submit
   `min_similarity` → Number, `acoustic_fallback` → bool; восстановление из localStorage
   умеет чекбокс.
3. **Конфиг** — проверка показала, что t01 уже добавил все поля и валидацию
   (`min_similarity` в [0,1], `acoustic_fallback` bool, `asr_mode` из ASR_MODES,
   cache-поля). Изменений в config.py не потребовалось; валидация новых значений
   покрыта тестами.
4. **Документация** — `docs/usage.md`: строки таблицы опций для 9 новых флагов с дефолтами,
   абзац о текстовом этапе (дефолт вкл, `--asr-mode off` = прежний путь, деградация без
   бэкенда), описание формы (поле/галочка, валидация, сохранение настроек).
   `docs/json-contracts.md` не менялся: формат artefakтов не менялся, поля run_report
   уже описаны в architecture.md (t08).

## Файлы

- `src/acoustic_sync/cli.py` (изменён)
- `src/acoustic_sync/web/app.py` (изменён)
- `src/acoustic_sync/web/jobs.py` (изменён)
- `src/acoustic_sync/web/static/index.html` (изменён)
- `src/acoustic_sync/web/static/app.js` (изменён)
- `docs/usage.md` (изменён)
- `tests/unit/test_cli_t09.py` (новый, 12 тестов)

## Требования

- R-022: флаги CLI с дефолтами спеки §5.2; `--asr-mode off` = прежний путь; справка `--help`
  содержит новые параметры (проверено), docs/usage.md обновлён.
- R-029/R-031/R-032: галочка (дефолт выкл) и поле min_similarity (дефолт 0.8, шаг 0.01,
  0..1) в форме; валидация на сервере до запуска (422 при некорректном значении);
  значения уходят в конфиг прогона → pipeline (t08 уже пишет их в run_report/text_matches).
- R-028 (часть сборки): новые статические файлы не требуют изменений в packaging
  (package data уже включены — форма раздаётся из того же каталога).

## Результат тестов

- `tests/unit`: 412 passed + 28 subtests (12 новых в test_cli_t09.py).
- Полный прогон: 415 passed, 2 skipped (существующие gated-тесты реального ASR,
  требуют ACOUSTIC_SYNC_RUN_ASR=1), 0 failed — регрессий нет.

## Отклонения / заметки

- Имя CLI-флага для порога — `--min-similarity` (по образцу `--min-overlap`/
  `--confidence-threshold`), алиас `--min_similarity` принят для совпадения с именем
  поля UI/конфига; в UI поле называется `min_similarity`.
- В UI-форме нет отдельных полей asr_mode/model/device/language/cache — спека §5.2
  требует для формы только галочку и min_similarity (R-031/R-032); остальные параметры
  доступны через CLI, дефолты едина для CLI и UI.
- docs/PROGRESS.md в проекте нет.
- Browser-QA (визуальная проверка формы) остаётся за QA-этапом; форма покрыта UT
  (наличие элементов, дефолты, валидация API).