"""Stage-1 ASR package: interface, implementations and the transcript cache.

Importing this package must never require the optional ``faster-whisper``
package (R-008); the backend module is imported lazily by the factory.
"""
from .base import (ENGINE_FASTER_WHISPER, ENGINE_FAKE, KNOWN_LANGUAGES, Segment,
                   Transcriber, TranscriptionResult, Word,
                   warn_unexpected_language)
from .cache import TranscriptCache, cache_key, make_document
from .fake import FakeTranscriber
from .stage import transcribe_stage


def create_transcriber(config):
    """Factory per config.asr_mode (R-008).

    ``off`` returns None (text stage disabled); ``faster-whisper`` builds the
    CTranslate2 backend with the configured model/device. The backend import
    happens here, so a missing package only fails when transcription is
    requested, never at import time.
    """
    if config.asr_mode == "off":
        return None
    if config.asr_mode == ENGINE_FASTER_WHISPER:
        from .faster_whisper_backend import FasterWhisperTranscriber
        return FasterWhisperTranscriber(model=config.asr_model, device=config.asr_device,
                                        language=config.asr_language)
    raise ValueError(f"Unknown asr_mode: {config.asr_mode!r}")


__all__ = ["ENGINE_FASTER_WHISPER", "ENGINE_FAKE", "KNOWN_LANGUAGES", "Segment",
           "Transcriber", "TranscriptionResult", "Word", "warn_unexpected_language",
           "TranscriptCache", "cache_key", "make_document", "FakeTranscriber",
           "create_transcriber", "transcribe_stage"]
