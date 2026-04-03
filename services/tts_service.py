"""
services/tts_service.py
───────────────────────
Thread-safe TTS foundation for ATTICUS.

The TTSService pushes speech jobs onto a queue consumed by a daemon
worker thread.  Interrupt-and-replace is achieved via a generation
counter — when a new ``speak_text()`` call arrives, the generation is
bumped and the backend is stopped; the worker discards stale jobs.

No private ``queue.Queue`` internals are mutated.
"""

from __future__ import annotations

import contextlib
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import wave
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from core.logging_config import get_logger

log = get_logger("tts_service")


@dataclass(frozen=True, slots=True)
class TTSSpendEstimate:
    """Estimated TTS usage/cost metadata for one speech request."""

    provider: str = "openai"
    model: str = "gpt-4o-mini-tts"
    input_chars: int = 0
    input_tokens_est: int = 0
    output_audio_tokens_est: int = 0
    cost_usd_est: float = 0.0


@dataclass(frozen=True, slots=True)
class TTSEvent:
    """Lifecycle event emitted by TTSService."""

    status: str
    message: str | None = None
    spend_estimate: TTSSpendEstimate | None = None


class TTSBackend(Protocol):
    """Protocol for pluggable TTS backends."""

    def speak(self, text: str) -> TTSSpendEstimate | None: ...
    def stop(self) -> None: ...
    def is_available(self) -> bool: ...


class DummyTTSBackend:
    """Simulates TTS playback without external dependencies.

    Logs the first 80 chars and sleeps in short intervals so the
    stop event is responsive.
    """

    def __init__(self) -> None:
        self._stop_event = threading.Event()
        self._event_callback: Callable[[TTSEvent], None] | None = None


    def set_event_callback(self, callback: Callable[[TTSEvent], None] | None) -> None:
        self._event_callback = callback

    def speak(self, text: str) -> TTSSpendEstimate | None:
        self._stop_event.clear()
        preview = text[:80].replace("\n", " ")
        log.info("[TTS DUMMY SPEAK]: %s…", preview)
        for _ in range(3):
            if self._stop_event.is_set():
                log.debug("[TTS DUMMY] interrupted")
                return None
            time.sleep(0.5)
        log.debug("[TTS DUMMY] finished")
        return None

    def stop(self) -> None:
        self._stop_event.set()

    def is_available(self) -> bool:
        return True


# ── OpenAI TTS Backend ───────────────────────────────────────────────────────

# Guard OpenAI import — mirrors the pattern in providers/openai_provider.py
_OpenAIClient: Any = None
try:
    from openai import OpenAI as _ImportedOpenAI

    _OpenAIClient = _ImportedOpenAI
except ImportError:  # pragma: no cover
    pass


def _find_player() -> tuple[str, ...] | None:
    """Return the platform-appropriate audio playback command tuple, or None."""
    if sys.platform == "darwin":
        if shutil.which("afplay"):
            return ("afplay",)
    elif sys.platform == "win32":
        # Use a MediaPlayer-based PowerShell path for MP3 playback on the
        # Windows default output device. SoundPlayer is WAV-only.
        return (
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-STA",
            "-Command",
            "Add-Type -AssemblyName PresentationCore; "
            "$player = New-Object System.Windows.Media.MediaPlayer; "
            "$player.Open([Uri]::new('{path}')); "
            "$player.Volume = 1.0; "
            "$player.Play(); "
            "$deadline = [DateTime]::UtcNow.AddSeconds(10); "
            "while (-not $player.NaturalDuration.HasTimeSpan) { "
            "if ([DateTime]::UtcNow -gt $deadline) { throw 'Timed out waiting for media duration.' }; "
            "Start-Sleep -Milliseconds 50 }; "
            "$durationMs = [int][Math]::Ceiling($player.NaturalDuration.TimeSpan.TotalMilliseconds); "
            "if ($durationMs -le 0) { throw 'Media duration unavailable.' }; "
            "Start-Sleep -Milliseconds ($durationMs + 150); "
            "$player.Stop(); "
            "$player.Close()",
        )
    else:
        # Linux: prefer paplay (PulseAudio), fallback aplay (ALSA)
        for cmd in ("paplay", "aplay"):
            if shutil.which(cmd):
                return (cmd,)
    return None


def _response_format_for_platform() -> str:
    """Return the OpenAI TTS response_format for the current platform."""
    return "mp3" if sys.platform == "win32" else "wav"


def _temp_suffix_for_response_format(response_format: str) -> str:
    """Map the requested response format to a temp-file suffix."""
    return f".{response_format}"


def _validate_nonempty_audio_file(path: str | Path) -> bool:
    """Basic validation for non-WAV audio payloads."""
    try:
        p = Path(path)
        return p.exists() and p.stat().st_size > 0
    except OSError:
        return False


def _powershell_quote(value: str) -> str:
    """Escape a string for safe embedding in a single-quoted PowerShell literal."""
    return value.replace("'", "''")


TTS_FIRST_CHUNK_CHARS: int = 150
TTS_MAX_CHUNK_CHARS: int = 800

# 5-minute speech buffer: ~150 wpm x 5 min x ~6 chars/word = ~4500 chars.
# Text exceeding this limit is truncated from the front (keeping the most
# recent content) before entering the chunking pipeline.
TTS_MAX_SPEECH_CHARS: int = 4_500


def _truncate_to_speech_limit(text: str, limit: int = TTS_MAX_SPEECH_CHARS) -> tuple[str, bool]:
    """Truncate *text* to at most *limit* characters, keeping the tail.

    Returns ``(text, was_truncated)``.  When truncation is needed the cut
    point is moved forward to the nearest paragraph or sentence boundary
    so speech doesn't start mid-word.
    """
    if len(text) <= limit:
        return text, False

    # Keep the rightmost `limit` chars, then seek a clean break point.
    tail = text[-limit:]

    # Prefer a paragraph break (\n\n) or single newline first.
    for sep in ("\n\n", "\n", ". ", "? ", "! "):
        idx = tail.find(sep)
        if idx != -1 and idx < len(tail) // 2:
            # Only use the break if it's in the first half of the tail —
            # otherwise we'd throw away too much useful content.
            tail = tail[idx + len(sep):]
            return tail, True

    # No clean break found — fall back to a space boundary.
    space_idx = tail.find(" ")
    if space_idx != -1:
        tail = tail[space_idx + 1:]

    return tail, True


def _split_chunks(
    text: str,
    first_max: int = TTS_FIRST_CHUNK_CHARS,
    normal_max: int = TTS_MAX_CHUNK_CHARS,
) -> list[str]:
    """Split text dynamically: a small first chunk for fast TTFB, then standard chunks.

    The first chunk targets ``first_max`` characters (default 150) so the
    TTS API returns audio almost instantly.  Subsequent chunks use
    ``normal_max`` (default 3000).  Splits prefer sentence boundaries.
    """
    if not text:
        return [text]
    chunks: list[str] = []
    current = 0
    is_first = True

    while current < len(text):
        limit = first_max if is_first else normal_max
        end = min(current + limit, len(text))

        if end < len(text):
            for sep in (". ", "? ", "! ", "\n"):
                last = text.rfind(sep, current, end)
                if last > current:
                    end = last + len(sep)
                    break

        chunk = text[current:end]
        if chunk:
            chunks.append(chunk)
        current = end
        is_first = False

    return chunks or [text]


class OpenAITTSBackend:
    """Real TTS backend using the OpenAI Audio Speech API.

    Implements a Producer-Consumer pipeline: a background fetcher thread
    downloads audio payloads into a RAM queue while the player consumes
    the queue, writes just-in-time temporary files, and plays them.
    The first chunk is sized at ~150 chars for fast time-to-first-byte;
    subsequent chunks use the standard 3000-char limit.
    """

    def __init__(
        self,
        api_key: str,
        model: str = "gpt-4o-mini-tts",
        voice: str = "alloy",
        cost_per_million_chars: float = 15.0,
    ) -> None:
        if _OpenAIClient is None:
            raise RuntimeError("openai package is not installed")
        self._client: Any = _OpenAIClient(api_key=api_key)
        self._model = model
        self._voice = voice
        self._cost_per_million_chars = cost_per_million_chars
        self._stop_event = threading.Event()
        self._playback_proc: subprocess.Popen[bytes] | None = None
        self._proc_lock = threading.Lock()
        self._player_cmd = _find_player()
        self._response_format = _response_format_for_platform()
        self._event_callback: Callable[[TTSEvent], None] | None = None

    def set_event_callback(self, callback: Callable[[TTSEvent], None] | None) -> None:
        """Wire the lifecycle event callback from TTSService."""
        self._event_callback = callback

    def speak(self, text: str) -> TTSSpendEstimate | None:
        """Synthesize and play speech using a concurrent producer-consumer pipeline.

        A background fetcher thread downloads audio chunks into a RAM
        queue while this method (running on the TTS worker thread) plays
        them back-to-back for near-gapless output.
        """
        self._stop_event.clear()
        if not text.strip():
            return None

        chunks = _split_chunks(text.strip())
        total_chars = sum(len(c) for c in chunks)
        any_chunk_played = False

        log.info(
            "OpenAI TTS: starting pipeline (%d chunks, %d chars, model=%s, voice=%s)",
            len(chunks), total_chars, self._model, self._voice,
        )

        # RAM buffer: holds (chunk_index, bytes) tuples, Exception, or None sentinel
        audio_queue: queue.Queue[tuple[int, bytes] | Exception | None] = queue.Queue()

        # Start the producer (fetcher) thread
        fetch_thread = threading.Thread(
            target=self._fetch_worker,
            args=(chunks, audio_queue),
            daemon=True,
            name="atticus-tts-fetcher",
        )
        fetch_thread.start()

        # Consumer loop — runs synchronously on the TTS worker thread
        played_first = False
        # D132: Track cost incrementally per chunk (API-incurred at fetch time)
        chars_played = 0
        try:
            while True:
                if self._stop_event.is_set():
                    break

                try:
                    item = audio_queue.get(timeout=0.1)
                except queue.Empty:
                    continue

                if item is None:  # EOF sentinel
                    break
                if isinstance(item, Exception):
                    log.error("OpenAI TTS fetch pipeline error: %s", item)
                    break

                chunk_index, audio_data = item

                if self._stop_event.is_set():
                    break

                # D132: Record cost immediately — the API call already succeeded
                # when the chunk arrives in the queue. Cost is incurred regardless
                # of whether local playback succeeds.
                chunk_chars = len(chunks[chunk_index]) if chunk_index < len(chunks) else 0
                chars_played += chunk_chars
                chunk_cost = (chunk_chars / 1_000_000.0) * self._cost_per_million_chars
                if chunk_cost > 0 and self._event_callback is not None:
                    self._event_callback(TTSEvent(
                        status="cost_incurred",
                        spend_estimate=TTSSpendEstimate(
                            provider="openai",
                            model=self._model,
                            input_chars=chars_played,
                            input_tokens_est=max(1, chars_played // 4),
                            cost_usd_est=(chars_played / 1_000_000.0) * self._cost_per_million_chars,
                        ),
                    ))

                # Fire "playing" event once on first chunk
                if not played_first and self._event_callback is not None:
                    self._event_callback(TTSEvent(status="playing"))

                success = self._play_audio_bytes(chunk_index, audio_data)
                if success:
                    any_chunk_played = True
                    played_first = True
        except Exception as exc:  # DEBT-02: TTS SDK boundary
            log.error("OpenAI TTS consumer error: %s", exc)

        if not any_chunk_played:
            return None

        input_tokens_est = max(1, total_chars // 4)
        cost_est = (total_chars / 1_000_000.0) * self._cost_per_million_chars
        log.info("OpenAI TTS: pipeline complete (%d chars, est $%.6f)", total_chars, cost_est)

        return TTSSpendEstimate(
            provider="openai",
            model=self._model,
            input_chars=total_chars,
            input_tokens_est=input_tokens_est,
            cost_usd_est=cost_est,
        )

    def _fetch_worker(
        self,
        chunks: list[str],
        q: queue.Queue[tuple[int, bytes] | Exception | None],
    ) -> None:
        """Producer: fetch audio payloads from OpenAI into RAM."""
        try:
            for i, chunk in enumerate(chunks):
                if self._stop_event.is_set():
                    break

                log.info(
                    "OpenAI TTS: synthesizing chunk %d/%d (%d chars)",
                    i + 1, len(chunks), len(chunk),
                )

                with self._client.audio.speech.with_streaming_response.create(
                    model=self._model,
                    voice=self._voice,
                    input=chunk,
                    response_format=self._response_format,
                ) as response:
                    audio_data = response.read()

                if self._stop_event.is_set():
                    break

                q.put((i, audio_data))
                log.debug("OpenAI TTS: buffered chunk %d into RAM (%d bytes)", i + 1, len(audio_data))

        except Exception as exc:  # DEBT-02: TTS SDK boundary
            if not self._stop_event.is_set():
                q.put(exc)
        finally:
            q.put(None)  # EOF sentinel

    def _play_audio_bytes(self, chunk_index: int, audio_data: bytes) -> bool:
        """Write bytes to a temp file, play via platform subprocess, clean up."""
        tmp_path: str | None = None
        try:
            fd, tmp_path = tempfile.mkstemp(
                suffix=_temp_suffix_for_response_format(self._response_format),
                prefix=f"atticus_tts_c{chunk_index}_",
            )
            os.write(fd, audio_data)
            os.close(fd)

            if not self._validate_audio_file(tmp_path):
                log.warning(
                    "OpenAI TTS: invalid %s audio payload at chunk %d",
                    self._response_format, chunk_index,
                )
                return False

            if self._player_cmd is None:
                log.warning("No audio player found on this platform")
                return False

            cmd: tuple[str, ...]
            if sys.platform == "win32":
                escaped_path = _powershell_quote(tmp_path)
                cmd = tuple(
                    part.replace("{path}", escaped_path) for part in self._player_cmd
                )
            else:
                cmd = (*self._player_cmd, tmp_path)

            log.debug("OpenAI TTS: playing chunk %d with %s", chunk_index, cmd[0])
            with self._proc_lock:
                if self._stop_event.is_set():
                    return False
                self._playback_proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                )

            proc = self._playback_proc
            while proc.poll() is None:
                if self._stop_event.is_set():
                    self._kill_playback()
                    return False
                time.sleep(0.05)

            returncode = proc.returncode
            with self._proc_lock:
                self._playback_proc = None

            if returncode != 0:
                # D132: Suppress expected exit codes when stop was user-requested
                if self._stop_event.is_set() and returncode in (1, 9, 15):
                    log.debug(
                        "Audio player stopped (expected exit code %s after user stop)",
                        returncode,
                    )
                    return False
                stderr_out = proc.stderr.read().decode(errors="replace") if proc.stderr else ""
                log.warning("Audio player exited with code %s: %s", returncode, stderr_out[:200])
                return False

            return True

        except Exception as exc:  # DEBT-02: TTS SDK boundary
            log.error("Playback error on chunk %d: %s", chunk_index, exc)
            return False
        finally:
            if tmp_path is not None:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    log.debug("Could not remove temp file: %s", tmp_path)

    def _validate_audio_file(self, path: str | Path) -> bool:
        """Validate the synthesized audio payload for the active response format."""
        if self._response_format == "wav":
            return self._validate_wav(path)
        return _validate_nonempty_audio_file(path)

    @staticmethod
    def _validate_wav(path: str | Path) -> bool:
        """Strictly validate that the file is a playable WAV with audio frames."""
        try:
            p = Path(path)
            if not p.exists() or p.stat().st_size == 0:
                return False
            with wave.open(str(p), "rb") as wf:
                channels = wf.getnchannels()
                width = wf.getsampwidth()
                rate = wf.getframerate()
                frames = wf.getnframes()
            return channels > 0 and width > 0 and rate > 0 and frames > 0
        except wave.Error as exc:
            log.error("WAV validation failed (corrupt header): %s", exc)
            return False
        except Exception as exc:  # DEBT-02: TTS SDK boundary
            log.error("WAV validation failed (unexpected error): %s", exc)
            return False

    def stop(self) -> None:
        """Signal stop and kill any in-progress playback subprocess."""
        self._stop_event.set()
        self._kill_playback()

    def is_available(self) -> bool:
        return self._client is not None and self._player_cmd is not None

    def _kill_playback(self) -> None:
        with self._proc_lock:
            proc = self._playback_proc
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=2.0)
                except Exception:  # DEBT-02: TTS SDK boundary — cleanup must not raise
                    with contextlib.suppress(Exception):
                        proc.kill()
                self._playback_proc = None


@dataclass(frozen=True, slots=True)
class _TTSJob:
    """Internal speech job with a generation stamp for stale-job detection."""

    text: str
    generation: int


class TTSService:
    """Background TTS worker with interrupt-and-replace semantics.

    Each ``speak_text()`` call bumps an internal generation counter and
    signals the backend to stop.  The worker thread discards any job whose
    generation does not match the current counter, ensuring only the most
    recent request is played.
    """

    def __init__(self, backend: TTSBackend) -> None:
        self._backend = backend
        self._queue: queue.Queue[_TTSJob | None] = queue.Queue()
        self._generation = 0
        self._lock = threading.Lock()
        self._callback: Callable[[TTSEvent], None] | None = None
        self._worker = threading.Thread(
            target=self._process_queue,
            daemon=True,
            name="atticus-tts-worker",
        )
        self._worker.start()

    @property
    def is_available(self) -> bool:
        return self._backend.is_available()

    def set_callback(self, callback: Callable[[TTSEvent], None] | None) -> None:
        self._callback = callback
        backend_setter = getattr(self._backend, "set_event_callback", None)
        if callable(backend_setter):
            backend_setter(callback)

    def speak_text(self, text: str) -> None:
        """Queue text for speech, interrupting any in-progress playback.

        Text longer than :data:`TTS_MAX_SPEECH_CHARS` (~5 min of speech)
        is truncated from the front so that only the most recent content
        is spoken.
        """
        text, was_truncated = _truncate_to_speech_limit(text)
        if was_truncated:
            log.info(
                "TTS input truncated to %d chars (~5 min speech buffer)",
                len(text),
            )
            self._emit_event(TTSEvent(
                status="queued",
                message="Text truncated to ~5 min of speech (most recent kept).",
            ))
        with self._lock:
            self._generation += 1
            gen = self._generation
        self._backend.stop()
        self._queue.put(_TTSJob(text=text, generation=gen))
        self._emit_event(TTSEvent(status="queued"))

    def stop(self) -> None:
        """Stop current playback without queuing new speech."""
        with self._lock:
            self._generation += 1
        self._backend.stop()
        self._emit_event(TTSEvent(status="stopped"))

    def shutdown(self) -> None:
        """Signal the worker thread to exit."""
        self.stop()
        self._queue.put(None)

    def _process_queue(self) -> None:
        """Worker loop — runs in daemon thread."""
        while True:
            job = self._queue.get()
            if job is None:
                log.info("TTS worker shutting down")
                break
            # Stale-job check: skip if generation has moved on
            with self._lock:
                current_gen = self._generation
            if job.generation != current_gen:
                log.debug("TTS worker: discarding stale job (gen %d, current %d)",
                          job.generation, current_gen)
                continue
            try:
                self._emit_event(TTSEvent(status="synthesizing"))
                estimate = self._backend.speak(job.text)
                with self._lock:
                    current_gen = self._generation
                if job.generation != current_gen:
                    self._emit_event(TTSEvent(status="stopped"))
                elif estimate is not None:
                    self._emit_event(TTSEvent(status="completed", spend_estimate=estimate))
                else:
                    self._emit_event(TTSEvent(status="failed_playback", message="No audio produced"))
            except Exception as exc:  # DEBT-02: TTS SDK boundary
                log.error("TTS backend error: %s", exc)
                self._emit_event(TTSEvent(status="failed_playback", message=str(exc)))

    def _emit_event(self, event: TTSEvent) -> None:
        callback = self._callback
        if callback is None:
            return
        try:
            callback(event)
        except Exception as exc:  # DEBT-02: TTS SDK boundary
            log.debug("Ignoring TTS callback error: %s", exc)
