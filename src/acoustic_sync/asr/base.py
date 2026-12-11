"""Stage-1 ASR boundary (R-008): the pipeline only talks to ``Transcriber``.

The interface hides engine loading and inference behind a single method, so
tests and alternative backends (openai-whisper, a deterministic double) need
no changes in later stages. Segment times are reference-relative seconds
(R-002/R-003).
"""
from abc import ABC, abstractmethod
import logging
from dataclasses import dataclass, field

log = logging.getLogger("acoustic_sync.asr")

ENGINE_FASTER_WHISPER = "faster-whisper"
ENGINE_FAKE = "fake"
KNOWN_LANGUAGES = ("ru", "en")


def warn_unexpected_language(language):
    """R-009: languages other than ru/en are accepted but logged as a warning."""
    if language and language != "auto" and language not in KNOWN_LANGUAGES:
        log.warning("Unexpected transcript language %r (expected ru or en); continuing", language)


@dataclass(frozen=True)
class Word:
    start_s: float
    end_s: float
    text: str


@dataclass(frozen=True)
class Segment:
    start_s: float
    end_s: float
    text: str
    words: tuple[Word, ...] = ()


@dataclass(frozen=True)
class TranscriptionResult:
    """Engine output for one reference audio file."""
    language: str
    duration_seconds: float
    segments: tuple[Segment, ...] = ()


class Transcriber(ABC):
    """ASR interface: one reference file -> segments with seconds, language, duration."""

    engine = ""

    @abstractmethod
    def transcribe(self, audio_path):
        """Transcribe ``audio_path`` (mono PCM reference, config sample rate)."""
        raise NotImplementedError
