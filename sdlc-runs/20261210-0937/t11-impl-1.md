# t11 — Замеры M1–M4 на E-2, RAM, offline, итоговый отчёт

## Статус: done

## Что сделано
- `scripts/benchmark_t11.py` — детерминированный скрипт замеров (argparse: `--seed 20261210 --sources 20 --min-minutes 5 --max-minutes 30 --group-size 3 --max-offset-seconds 45 --workdir --metrics --skip-e1 --reuse-e2`):
  - генерация/переиспользование E-2 через `tests/fixtures/benchmark_e2.py`;
  - конфигурации A (ASR off, полный поиск — baseline R-024), B (text stage + сужение, дефолтная галочка), C (`acoustic_fallback=True`), B2 (кэш-повтор, M4), D (`cache_limit_bytes=64 KiB`, эвикция);
  - все конфигурации под offline-guard'ом (`socket.socket.connect/create_connection/getaddrinfo` → счётчик попыток);
  - RSS-сэмплер psutil (20 мс) на каждый прогон; wall-clock по этапам из run_report;
  - E-1 (100 × 8 с) через subprocess `tests/performance/benchmark`, сравнение с задокументированным baseline 7.156 с / 140.18 MiB;
  - запись всех чисел в `sdlc-runs/20261210-0937/t11-metrics.json`.
- `tests/fixtures/t11_benchmark.py` — `OracleTranscriber` (ground-truth транскрипты по PCM-подписю wav, счётчик вызовов) и `evaluate()` (sign-robust сравнение по модулю, допуск 1 с; принято решение не менять знак движка — t10-qa-1).
- `tests/unit/test_t11_benchmark.py` — 4 теста (детерминированность evaluate, tolerance-границы, счётчик кэша, sign-robust).
- `docs/validation-report.md` — добавлена секция t11/E-2.
- Итоговый отчёт: `sdlc-runs/20261210-0937/t11-report.md`.

## Ключевые результаты
- M1: B/A = **3.289×** (цель ≥3× выполнена; прогон 1: 3.20×).
- M2: все найденные смещения — ошибка 0.0 с (A: 12/12, B: 6/12, C: 12/12); потеря полноты пар у B 50 п.п. — цель ≤2 п.п. не выполнена, корень: recall bounded n-gram индекса (`MAX_POSTINGS_PER_NGRAM=100`, `candidate_limit=20`) на повторяющемся синтетическом тексте E-2; задокументировано, движок/текстовый этап не менялись.
- M3: A/C — 20/20 источников, 6/6 групп, 0 ложных cross-group; B — 10/20, 4/6, 0 ложных.
- M4: B2 — 20 cache hits, 0 misses, 0 вызовов ASR; D — лимит 64 KiB соблюдён (58396 B).
- RAM: 402.5 / 412.9 / 413.4 MiB (A/B/C) на 281 мин аудио.
- Offline: 0 исходящих попыток на всех конфигурациях.
- E-1: 13.9–14.9 с / 151.5 MiB; A/B-проверка на оригинальном коде (stash src/) дала те же числа → расхождение с baseline 7.156 с средовое, не регрессия.
- R-024: выполнен. R-025: выполнен для галочки on (C), не выполнен для галочки off (B) на E-2 — честно зафиксировано с корневой причиной.
- Калибровка min_similarity: within-group 1.0; cross-group max 0.8288 / mean 0.49 — дефолт 0.8 не даёт гарантии исключения cross-group на таком тексте (t10-qa-2).

## Проверки
- `.venv/bin/python -m pytest -q` → 431 passed, 2 skipped, 28 subtests (базовое 427 + 4 новых). Регрессий нет.
- Прогон замеров: `results/t11/run.log`, метрики `sdlc-runs/20261210-0937/t11-metrics.json`.

## Отклонения / примечания
1. ASR в полных прогонах заменён `OracleTranscriber` — синтетические тоны E-2 невосстановимы faster-whisper; это позволяет мерить matching без ASR-деградации. Реальный faster-whisper не вызывался (иначе — сетевая загрузка модели).
2. D в прогоне 1 не проверил лимит кэша (баг скрипта: `replace()` без `cache_limit_bytes`) — исправлено, прогон 2: лимит соблюдён.
3. `evaluate()` в прогоне 2 писал поле `accepted_matches` до правки фикстуры (принято только-ошибившихся записей); в итоговом `t11-metrics.json` поле корректно (accepted-only), раздел comparisons верен в обоих прогонах.
4. Файлы docs/CODEMAP.md / CONTRACTS.md / PROGRESS.md в проекте отсутствуют.

## Изменённые файлы
- scripts/benchmark_t11.py (новый)
- tests/fixtures/t11_benchmark.py (новый)
- tests/unit/test_t11_benchmark.py (новый)
- sdlc-runs/20261210-0937/t11-metrics.json (новый)
- sdlc-runs/20261210-0937/t11-report.md (новый)
- docs/validation-report.md (секция t11/E-2)