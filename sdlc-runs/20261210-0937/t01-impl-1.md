# t01 impl-1: JSON-схема транскрипта + параметры конфигурации

- status: done
- дата: 2026-12-10

## Что сделано

1. **Схема артефакта** `src/acoustic_sync/schemas/transcript.json` (Draft 2020-12, `schema_version: "1.0"`):
   - корень: `schema_version`, `transcripts` (массив, может быть пустым);
   - запись на источник/поток: `media_id`, `file_path`, `language`, `engine`, `model`, `device` (опц.),
     `sample_rate` (enum 11025/22050, строгий integer), `origin_samples` (integer, может быть отрицательным —
     как в манифесте), `stream_index`, `duration_seconds`, `segments`, `statistics`;
   - сегмент: `start_s`, `end_s`, `text`, опционально `words` [{start_s, end_s, text}] (R-002);
   - `statistics`: `segment_count`, `word_count`, `elapsed_seconds` (R-004: время выполнения).
2. **Валидация** `src/acoustic_sync/contracts.py`: `validate()` перестроен на диспетчизацию по kind
   (существующие проверки манифеста/синк-карты вынесены в `_validate_media` без изменения логики);
   добавлена `_validate_transcript`: отклоняются `start_s < 0`, `start_s > end_s`, убывающие `start_s`
   сегментов, убывающие/некорректные метки слов, дубли пар `(media_id, stream_index)`; тот же `media_id`
   на разных `stream_index` допустим. Проверка конечности чисел (NaN/inf) уже действовала глобально.
3. **Пересчёт времени** `src/acoustic_sync/transcript.py`: `segment_start_samples(start_s, origin_samples, sample_rate)`
   = `origin_samples + round(start_s * sample_rate)` — детерминированный переход «секунды относительно
   начала референса → сэмплы шкалы источника» (R-003); валидирует аргументы (bool не принимается за число).
4. **Конфигурация** `src/acoustic_sync/config.py` — новые поля со значениями по спеке (§5.2) и строгой
   валидацией в том же стиле, что и существующие:
   - `asr_mode: "off" | "faster-whisper"` (default `faster-whisper`; `off` — прежний чисто акустический путь, A-9);
   - `asr_model: "small"`, `asr_device: "cpu"`, `asr_language: "auto"` — непустые строки;
   - `min_similarity: 0.8` — число в [0, 1], bool отвергается;
   - `acoustic_fallback: False` — строго bool (R-008);
   - `cache_enabled: True`, `cache_dir: ~/.cache/acoustic-sync/transcripts` (вне `tmp_audio`, R-006),
     `cache_limit_bytes: 20GiB` (неотрицательный integer, 0 = без лимита); при `cache_enabled` путь обязан быть непустым.
   `Config()` без аргументов по-прежнему конструируется; существующие тесты конфига не менялись.
5. **Тесты** `tests/unit/test_transcript.py` (новый файл, 59 тестов с параметризацией): roundtrip через `atomic_json`/`read_json`;
   негативные case'ы по времени сегментов/слов (отрицательные, end<start, убывание, NaN, inf); дубли
   `(media_id, stream_index)`; типы полей схемы; детерминированность и корректность пересчёта с ненулевым/
   отрицательным origin и обоими sample_rate; дефолты конфига по спеке; отказ конфига на 22 некорректных
   комбинациях; границы `min_similarity`.
6. **Документация**: `docs/json-contracts.md` — раздел «transcript» и упоминание схемы в интро;
   `docs/architecture.md` — одно предложение о контракте и новых полях конфига в «Stage contracts».

## Проверки

- `.venv/bin/python -m pytest tests/unit -x -q` → **225 passed**, 2 warnings, 28 subtests (все существующие тесты зелёные).
- `.venv/bin/python -m pytest -q` (полный набор) → **226 passed**, 2 warnings, 28 subtests.
- Регрессий нет: изменённые существующие файлы (`contracts.py`, `config.py`) не сломаали ни одного прежнего теста;
  тесты правились только внутри нового файла.

## Решения и отклонения

- Записи транскрипта ключуются парой `(media_id, stream_index)` (R-003 требует хранить оба поля); дубли пары
  отклоняются. Если t02 понадобится гранулярность по референсам, добавление массива — обратносместимое
  расширение схемы, контракт не ломается.
- `origin_samples` в записи транскрипта может быть отрицательным — как в манифесте (docs/json-contracts.md,
  раздел media_manifest); поэтому у поля нет `minimum: 0`.
- Параметры batch/window/pad_s/max_pairs и диагностика doctor (R-008, часть про ASR-availability) не входили
  в задание t01 — отложены до соответствующих фрагментов; `asr_mode="off"` уже покрывает «чисто акустический»
  путь на уровне конфига.
- CLI-флаги под новые параметры конфига не добавлялись (задание — только схема + Config + валидация);
  проводка в CLI/веб — за пределами t01.
