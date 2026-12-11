"""R-014 benchmark: exact comparisons as the source count N grows.

Builds N synthetic sources of ``windows`` windows each, drawn from a shared
vocabulary (every third source is an exact duplicate of an earlier one, so
cross-source pairs exist). Runs ``find_text_pairs`` and prints the measured
number of exact similarity evaluations next to the naive all-pairs bound
``windows^2 * N * (N - 1) / 2``.
"""
import random
import sys
import time

from acoustic_sync.textmatch import WindowedText, find_text_pairs

VOCAB = [
    "приветствую вас дорогие друзья",
    "сегодня мы поговорим о звуке",
    "настройка микрофона имеет значение",
    "обработка аудио требует времени",
    "синхронизация дорожек это важно",
    "качество звука прежде всего",
    "проверка связи раз раз",
    "добро пожаловать на канал",
    "не забудьте подписаться",
    "до встречи новых видео",
]


def build_entries(n_sources, windows_per_source, seed=7):
    rng = random.Random(seed)
    texts = []
    for i in range(n_sources):
        phrase_count = rng.randint(3, len(VOCAB))
        texts.append(" ".join(rng.sample(VOCAB, phrase_count)))
    entries = []
    for i in range(n_sources):
        # every third source duplicates an earlier one -> real cross-source pairs
        text = texts[i] if i % 3 else texts[i // 2]
        chunk = max(1, len(text) // windows_per_source)
        for w in range(windows_per_source):
            start = w * chunk
            entries.append(WindowedText(
                f"src_{i:03d}", w * 10.0, (w + 1) * 10.0,
                text[start:start + chunk] or text))
    return entries


def main():
    windows = 10
    print(f"{'N':>4} {'windows':>8} {'comparisons':>12} {'naive_bound':>12} "
          f"{'pairs':>7} {'seconds':>8}")
    for n in (5, 10, 20, 50):
        entries = build_entries(n, windows)
        start = time.monotonic()
        result = find_text_pairs(entries, 0.8, 5)
        elapsed = time.monotonic() - start
        naive = windows * windows * n * (n - 1) // 2
        print(f"{n:>4} {result.stats.window_count:>8} "
              f"{result.stats.comparison_count:>12} {naive:>12} "
              f"{result.stats.pair_count:>7} {elapsed:>8.3f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
