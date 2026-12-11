"""Default ASR implementation: faster-whisper (CTranslate2), optional dependency.

Importing this module never imports ``faster_whisper``; the package is loaded
lazily so the base installation, imports and tests keep working without it
(R-008). Model identifier, device and compute type come from the config.
"""
import logging

from .base import (ENGINE_FASTER_WHISPER, Segment, Transcriber,
                   TranscriptionResult, Word, warn_unexpected_language)

log = logging.getLogger("acoustic_sync.asr.faster_whisper")


class FasterWhisperTranscriber(Transcriber):
    engine = ENGINE_FASTER_WHISPER

    def __init__(self, model="small", device="cpu", language="auto", compute_type="int8"):
        try:
            from faster_whisper import WhisperModel
        except ImportError:
            raise ImportError(
                "ASR requires faster-whisper. Install acoustic-sync[asr] or requirements/asr.txt."
            ) from None
        self.model = model
        self.device = device
        self.language_setting = language
        self.compute_type = compute_type
        self._model = WhisperModel(model, device=device, compute_type=compute_type)

    def transcribe(self, audio_path):
        # "auto" -> engine detects the language per source (R-009); the detected
        # value is fixed in the artifact by the caller.
        language = None if self.language_setting == "auto" else self.language_setting
        segments_iter, info = self._model.transcribe(str(audio_path), language=language,
                                                     word_timestamps=True, vad_filter=False)
        detected = getattr(info, "language", None) or self.language_setting
        warn_unexpected_language(detected)
        segments = []
        duration = 0.0
        for segment in segments_iter:
            words = tuple(Word(word.start, word.end, word.word)
                          for word in (segment.words or ()))
            segments.append(Segment(segment.start, segment.end, segment.text, words))
            duration = max(duration, segment.end)
        if duration == 0.0:
            duration = float(getattr(info, "duration", 0.0) or 0.0)
        return TranscriptionResult(str(detected), duration, tuple(segments))
