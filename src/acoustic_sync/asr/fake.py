"""Deterministic ASR double for tests (R-010, R-030).

Output depends only on constructor parameters, never on the audio file or the
clock, so two runs produce identical text and timings and the suite needs no
model or network. ``calls`` counts transcriptions for cache hit/miss tests.
"""
from .base import ENGINE_FAKE, Segment, Transcriber, TranscriptionResult, Word


class FakeTranscriber(Transcriber):
    engine = ENGINE_FAKE

    def __init__(self, language="ru", text="привет мир", segment_count=2,
                 segment_seconds=1.0, with_words=False):
        if type(segment_count) is not int or segment_count < 0:
            raise ValueError("segment_count must be a non-negative integer")
        if type(segment_seconds) is not float or segment_seconds <= 0:
            raise ValueError("segment_seconds must be a positive float")
        if type(with_words) is not bool:
            raise ValueError("with_words must be a boolean")
        self.language = language
        self.text = text
        self.segment_count = segment_count
        self.segment_seconds = segment_seconds
        self.with_words = with_words
        self.calls = 0
        self.last_path = None

    def transcribe(self, audio_path):
        self.calls += 1
        self.last_path = str(audio_path)
        segments = []
        for index in range(self.segment_count):
            start = index * self.segment_seconds
            end = start + self.segment_seconds
            words = ()
            if self.with_words:
                words = (Word(start, end, self.text),)
            segments.append(Segment(start, end, self.text, words))
        return TranscriptionResult(self.language, self.segment_count * self.segment_seconds,
                                   tuple(segments))
