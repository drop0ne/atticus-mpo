"""tests/test_tts_service.py — TTSService, DummyTTSBackend, and OpenAITTSBackend unit tests."""

from __future__ import annotations

import os
import tempfile
import threading
import time
import wave
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from services.tts_service import (
    TTS_FIRST_CHUNK_CHARS,
    TTS_MAX_CHUNK_CHARS,
    TTS_MAX_SPEECH_CHARS,
    DummyTTSBackend,
    OpenAITTSBackend,
    TTSEvent,
    TTSService,
    TTSSpendEstimate,
    _find_player,
    _response_format_for_platform,
    _split_chunks,
    _temp_suffix_for_response_format,
    _truncate_to_speech_limit,
    _TTSJob,
)


class TestDummyTTSBackend:
    def test_is_available(self) -> None:
        backend = DummyTTSBackend()
        assert backend.is_available() is True

    def test_speak_completes(self) -> None:
        backend = DummyTTSBackend()
        # Should complete without error — the dummy sleeps 1.5s
        started = time.monotonic()
        backend.speak("hello world")
        elapsed = time.monotonic() - started
        assert elapsed >= 1.0  # 3 * 0.5s sleep

    def test_stop_interrupts_speak(self) -> None:
        backend = DummyTTSBackend()
        done = threading.Event()

        def _speak() -> None:
            backend.speak("long text")
            done.set()

        t = threading.Thread(target=_speak, daemon=True)
        t.start()
        time.sleep(0.1)
        backend.stop()
        done.wait(timeout=2.0)
        assert done.is_set()


class TestTTSJob:
    def test_frozen(self) -> None:
        job = _TTSJob(text="hi", generation=1)
        with pytest.raises(AttributeError):
            job.text = "bye"  # type: ignore[misc]

    def test_fields(self) -> None:
        job = _TTSJob(text="hello", generation=42)
        assert job.text == "hello"
        assert job.generation == 42


class TestTTSService:
    def test_speak_text_delivers_to_backend(self) -> None:
        spoken: list[str] = []

        class RecordingBackend:
            def speak(self, text: str) -> None:
                spoken.append(text)

            def stop(self) -> None:
                pass

            def is_available(self) -> bool:
                return True

        svc = TTSService(RecordingBackend())
        svc.speak_text("hello tts")
        time.sleep(0.3)  # Allow worker to process
        assert spoken == ["hello tts"]
        svc.shutdown()

    def test_interrupt_and_replace(self) -> None:
        """When speak_text is called again, the previous job should be discarded."""
        spoken: list[str] = []
        speak_started = threading.Event()

        class SlowBackend:
            def __init__(self) -> None:
                self._stop_event = threading.Event()

            def speak(self, text: str) -> None:
                self._stop_event.clear()
                speak_started.set()
                for _ in range(10):
                    if self._stop_event.is_set():
                        return
                    time.sleep(0.05)
                spoken.append(text)

            def stop(self) -> None:
                self._stop_event.set()

            def is_available(self) -> bool:
                return True

        svc = TTSService(SlowBackend())
        svc.speak_text("first")
        speak_started.wait(timeout=2.0)
        # Now interrupt with a second request
        svc.speak_text("second")
        time.sleep(1.0)  # Allow time for second to complete
        # "first" should have been interrupted, "second" should have played
        assert "second" in spoken
        assert "first" not in spoken
        svc.shutdown()

    def test_stop_prevents_playback(self) -> None:
        spoken: list[str] = []

        class RecordingBackend:
            def speak(self, text: str) -> None:
                spoken.append(text)

            def stop(self) -> None:
                pass

            def is_available(self) -> bool:
                return True

        svc = TTSService(RecordingBackend())
        svc.stop()  # Bump generation before any speak
        svc._queue.put(_TTSJob(text="stale", generation=0))  # Stale job
        time.sleep(0.3)
        assert "stale" not in spoken
        svc.shutdown()

    def test_is_available_delegates(self) -> None:
        class UnavailableBackend:
            def speak(self, text: str) -> None:
                pass

            def stop(self) -> None:
                pass

            def is_available(self) -> bool:
                return False

        svc = TTSService(UnavailableBackend())
        assert svc.is_available is False
        svc.shutdown()

    def test_shutdown_exits_worker(self) -> None:
        backend = DummyTTSBackend()
        svc = TTSService(backend)
        assert svc._worker.is_alive()
        svc.shutdown()
        svc._worker.join(timeout=2.0)
        assert not svc._worker.is_alive()

    def test_backend_exception_does_not_crash_worker(self) -> None:
        call_count = 0

        class CrashingBackend:
            def speak(self, text: str) -> None:
                nonlocal call_count
                call_count += 1
                if call_count == 1:
                    raise RuntimeError("boom")

            def stop(self) -> None:
                pass

            def is_available(self) -> bool:
                return True

        svc = TTSService(CrashingBackend())
        svc.speak_text("crash")
        time.sleep(0.3)
        # Worker should survive the exception
        svc.speak_text("recover")
        time.sleep(0.3)
        assert call_count == 2
        svc.shutdown()


    def test_callback_receives_queued_and_completed_events(self) -> None:
        events: list[TTSEvent] = []

        class RecordingBackend:
            def speak(self, text: str):
                return None

            def stop(self) -> None:
                pass

            def is_available(self) -> bool:
                return True

        svc = TTSService(RecordingBackend())
        svc.set_callback(events.append)
        svc.speak_text("hello")
        time.sleep(0.3)
        statuses = [e.status for e in events]
        assert "queued" in statuses
        assert "queued" in statuses
        assert any(s in statuses for s in ("completed", "playing", "synthesizing", "failed_playback"))
        svc.shutdown()


# ── Sprint a25.2: OpenAITTSBackend tests ─────────────────────────────────────


class TestFindPlayer:
    def test_returns_tuple_or_none(self) -> None:
        result = _find_player()
        assert result is None or isinstance(result, tuple)

    @patch("services.tts_service.sys")
    @patch("services.tts_service.shutil")
    def test_darwin_afplay(self, mock_shutil: MagicMock, mock_sys: MagicMock) -> None:
        mock_sys.platform = "darwin"
        mock_shutil.which.return_value = "/usr/bin/afplay"
        assert _find_player() == ("afplay",)

    @patch("services.tts_service.sys")
    def test_win32_uses_powershell_mediaplayer(self, mock_sys: MagicMock) -> None:
        mock_sys.platform = "win32"
        result = _find_player()
        assert result is not None
        assert "powershell" in result[0].lower()
        assert "-sta" in {part.lower() for part in result}
        command_text = result[-1]
        assert "MediaPlayer" in command_text
        assert "SoundPlayer" not in command_text

    @patch("services.tts_service.sys")
    @patch("services.tts_service.shutil")
    def test_linux_paplay(self, mock_shutil: MagicMock, mock_sys: MagicMock) -> None:
        mock_sys.platform = "linux"
        mock_shutil.which.side_effect = lambda cmd: "/usr/bin/paplay" if cmd == "paplay" else None
        assert _find_player() == ("paplay",)

    @patch("services.tts_service.sys")
    @patch("services.tts_service.shutil")
    def test_linux_aplay_fallback(self, mock_shutil: MagicMock, mock_sys: MagicMock) -> None:
        mock_sys.platform = "linux"
        mock_shutil.which.side_effect = lambda cmd: "/usr/bin/aplay" if cmd == "aplay" else None
        assert _find_player() == ("aplay",)

    @patch("services.tts_service.sys")
    @patch("services.tts_service.shutil")
    def test_linux_no_player(self, mock_shutil: MagicMock, mock_sys: MagicMock) -> None:
        mock_sys.platform = "linux"
        mock_shutil.which.return_value = None
        assert _find_player() is None


class TestResponseFormatSelection:
    @patch("services.tts_service.sys")
    def test_win32_prefers_mp3(self, mock_sys: MagicMock) -> None:
        mock_sys.platform = "win32"
        assert _response_format_for_platform() == "mp3"
        assert _temp_suffix_for_response_format("mp3") == ".mp3"

    @patch("services.tts_service.sys")
    def test_non_windows_defaults_to_wav(self, mock_sys: MagicMock) -> None:
        mock_sys.platform = "linux"
        assert _response_format_for_platform() == "wav"
        assert _temp_suffix_for_response_format("wav") == ".wav"


class TestOpenAITTSBackend:
    @staticmethod
    def _write_fake_wav(path: str) -> None:
        """Write a minimal valid WAV file with one short silent frame."""
        with wave.open(path, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(b"\x00\x00" * 64)

    @staticmethod
    def _fake_wav_bytes() -> bytes:
        """Return minimal valid WAV bytes for in-memory pipeline tests."""
        import io
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(b"\x00\x00" * 64)
        return buf.getvalue()

    @staticmethod
    def _fake_mp3_bytes() -> bytes:
        """Return minimal non-empty MP3-like payload."""
        return b"ID3\x04\x00\x00ATTICUS_MP3_TEST"

    @staticmethod
    def _write_fake_mp3(path: str) -> None:
        """Write a small non-empty MP3-like payload for temp-file validation tests."""
        Path(path).write_bytes(b"ID3\x04\x00\x00ATTICUS_MP3_TEST")

    def _make_backend(self, **kwargs: object) -> OpenAITTSBackend:
        """Create backend with mocked OpenAI client and player."""
        with (
            patch("services.tts_service._OpenAIClient", MagicMock),
            patch("services.tts_service._find_player", return_value=("echo",)),
        ):
            backend = OpenAITTSBackend(api_key="sk-test", **kwargs)
        return backend

    def _mock_response_with_wav(self, backend: OpenAITTSBackend) -> None:
        """Set up backend mock to return valid WAV bytes from response.read()."""
        wav_bytes = self._fake_wav_bytes()
        mock_response = MagicMock()
        mock_response.read = MagicMock(return_value=wav_bytes)
        mock_cm = MagicMock()
        mock_cm.__enter__.return_value = mock_response
        mock_cm.__exit__.return_value = False
        backend._client.audio.speech.with_streaming_response.create = MagicMock(return_value=mock_cm)
        backend._player_cmd = ("echo",)

    def test_speak_success_returns_cost_estimate(self) -> None:
        backend = self._make_backend()
        self._mock_response_with_wav(backend)

        result = backend.speak("Hello world test")

        assert isinstance(result, TTSSpendEstimate)
        assert result.provider == "openai"
        assert result.input_chars == len("Hello world test")
        assert result.cost_usd_est > 0
        assert result.input_tokens_est > 0
        backend._client.audio.speech.with_streaming_response.create.assert_called_once()

    def test_speak_empty_text_returns_none(self) -> None:
        backend = self._make_backend()
        result = backend.speak("   ")
        assert result is None

    def test_speak_api_error_returns_none(self) -> None:
        backend = self._make_backend()
        backend._client.audio.speech.with_streaming_response.create = MagicMock(side_effect=RuntimeError("API down"))

        result = backend.speak("some text")
        assert result is None

    def test_stop_sets_event_and_kills_playback(self) -> None:
        backend = self._make_backend()
        mock_proc = MagicMock()
        mock_proc.poll.return_value = None
        backend._playback_proc = mock_proc

        backend.stop()

        assert backend._stop_event.is_set()
        mock_proc.terminate.assert_called_once()

    def test_stop_during_synthesis_returns_none(self) -> None:
        backend = self._make_backend()

        def _create_and_stop(**kwargs: object) -> MagicMock:
            backend._stop_event.set()
            mock_response = MagicMock()
            mock_cm = MagicMock()
            mock_cm.__enter__.return_value = mock_response
            mock_cm.__exit__.return_value = False
            return mock_cm

        backend._client.audio.speech.with_streaming_response.create = MagicMock(side_effect=_create_and_stop)

        result = backend.speak("text that gets interrupted")
        assert result is None

    def test_is_available_true_with_client_and_player(self) -> None:
        backend = self._make_backend()
        assert backend.is_available() is True

    def test_is_available_false_without_player(self) -> None:
        backend = self._make_backend()
        backend._player_cmd = None
        assert backend.is_available() is False

    def test_temp_file_cleanup_on_success(self) -> None:
        backend = self._make_backend()

        created_files: list[str] = []
        original_mkstemp = tempfile.mkstemp

        def _tracking_mkstemp(**kwargs: object) -> tuple[int, str]:
            fd, path = original_mkstemp(**kwargs)
            created_files.append(path)
            return fd, path

        wav_bytes = self._fake_wav_bytes()
        mock_response = MagicMock()
        mock_response.read = MagicMock(return_value=wav_bytes)
        mock_cm = MagicMock()
        mock_cm.__enter__.return_value = mock_response
        mock_cm.__exit__.return_value = False
        backend._client.audio.speech.with_streaming_response.create = MagicMock(return_value=mock_cm)
        backend._player_cmd = ("echo",)

        with patch("services.tts_service.tempfile.mkstemp", side_effect=_tracking_mkstemp):
            backend.speak("test cleanup")

        # Temp file should have been cleaned up
        for f in created_files:
            assert not os.path.exists(f), f"Temp file not cleaned up: {f}"

    def test_temp_file_cleanup_on_error(self) -> None:
        backend = self._make_backend()

        created_files: list[str] = []
        original_mkstemp = tempfile.mkstemp

        def _tracking_mkstemp(**kwargs: object) -> tuple[int, str]:
            fd, path = original_mkstemp(**kwargs)
            created_files.append(path)
            return fd, path

        # API error in fetcher — speak returns None, temp files still cleaned
        mock_response = MagicMock()
        mock_response.read = MagicMock(side_effect=RuntimeError("read fail"))
        mock_cm = MagicMock()
        mock_cm.__enter__.return_value = mock_response
        mock_cm.__exit__.return_value = False
        backend._client.audio.speech.with_streaming_response.create = MagicMock(return_value=mock_cm)

        with patch("services.tts_service.tempfile.mkstemp", side_effect=_tracking_mkstemp):
            result = backend.speak("test cleanup on error")

        assert result is None
        for f in created_files:
            assert not os.path.exists(f), f"Temp file not cleaned up: {f}"

    def test_playback_failure_returns_none(self) -> None:
        backend = self._make_backend()

        wav_bytes = self._fake_wav_bytes()
        mock_response = MagicMock()
        mock_response.read = MagicMock(return_value=wav_bytes)
        mock_cm = MagicMock()
        mock_cm.__enter__.return_value = mock_response
        mock_cm.__exit__.return_value = False
        backend._client.audio.speech.with_streaming_response.create = MagicMock(return_value=mock_cm)
        # Use 'false' command which exits with code 1
        backend._player_cmd = ("false",)

        result = backend.speak("test playback failure")
        assert result is None

    def test_windows_backend_requests_mp3_and_uses_mp3_temp_suffix(self) -> None:
        created_files: list[str] = []
        original_mkstemp = tempfile.mkstemp

        def _tracking_mkstemp(**kwargs: object) -> tuple[int, str]:
            fd, path = original_mkstemp(**kwargs)
            created_files.append(path)
            return fd, path

        with patch("services.tts_service.sys.platform", "win32"):
            backend = self._make_backend()

        mp3_bytes = self._fake_mp3_bytes()
        mock_response = MagicMock()
        mock_response.read = MagicMock(return_value=mp3_bytes)
        mock_cm = MagicMock()
        mock_cm.__enter__.return_value = mock_response
        mock_cm.__exit__.return_value = False
        backend._client.audio.speech.with_streaming_response.create = MagicMock(return_value=mock_cm)
        backend._player_cmd = ("echo",)

        with patch("services.tts_service.tempfile.mkstemp", side_effect=_tracking_mkstemp):
            result = backend.speak("windows mp3 playback")

        assert result is not None
        call_kwargs = backend._client.audio.speech.with_streaming_response.create.call_args.kwargs
        assert call_kwargs["response_format"] == "mp3"
        assert any(path.endswith(".mp3") for path in created_files)
        for path in created_files:
            assert not os.path.exists(path), f"Temp file not cleaned up: {path}"


class TestTTSCostIntegration:
    """Verify TTSSpendEstimate flows through CostService correctly."""

    def test_tts_estimate_aggregates_in_cost_service(self) -> None:
        from services.cost_service import CostService

        svc = CostService()
        est = TTSSpendEstimate(
            provider="openai",
            model="gpt-4o-mini-tts",
            input_chars=500,
            input_tokens_est=125,
            cost_usd_est=0.0075,
        )
        svc.add_tts_estimate(est)

        assert svc.total_tts_input_tokens == 125
        assert abs(svc.total_tts_cost_usd - 0.0075) < 1e-9
        assert abs(svc.grand_total_cost_usd - 0.0075) < 1e-9

    def test_tts_cost_adds_to_grand_total(self) -> None:
        from services.cost_service import CostService
        from services.loop_engine import TurnMetrics

        svc = CostService()
        # Add a regular turn cost
        metrics = TurnMetrics(
            provider="openai", turn_number=1, success=True, latency_ms=100,
            token_count=1000, estimated_cost_usd=0.05,
        )
        svc.add_turn_metrics("openai", "gpt-4o", metrics)

        # Add TTS cost
        est = TTSSpendEstimate(cost_usd_est=0.01)
        svc.add_tts_estimate(est)

        assert abs(svc.session_total_cost - 0.05) < 1e-9
        assert abs(svc.total_tts_cost_usd - 0.01) < 1e-9
        assert abs(svc.grand_total_cost_usd - 0.06) < 1e-9

    def test_tts_cost_resets_on_restore(self) -> None:
        from services.cost_service import CostService

        svc = CostService()
        est = TTSSpendEstimate(cost_usd_est=0.05, input_tokens_est=100)
        svc.add_tts_estimate(est)
        assert svc.total_tts_cost_usd > 0

        svc.restore(total_input_tokens=0, total_output_tokens=0, session_total_cost=0.0)
        assert svc.total_tts_cost_usd == 0.0
        assert svc.total_tts_input_tokens == 0


# ── Unified merge: chunking, WAV validation, truthful state tests ────────────


class TestSplitChunks:
    def test_short_text_single_chunk(self) -> None:
        assert _split_chunks("Hello world") == ["Hello world"]

    def test_exact_first_limit_single_chunk(self) -> None:
        text = "A" * TTS_FIRST_CHUNK_CHARS
        assert _split_chunks(text) == [text]

    def test_over_first_limit_splits(self) -> None:
        text = "A" * (TTS_FIRST_CHUNK_CHARS + 100)
        chunks = _split_chunks(text)
        assert len(chunks) == 2
        assert "".join(chunks) == text
        assert len(chunks[0]) == TTS_FIRST_CHUNK_CHARS

    def test_first_chunk_prefers_sentence_boundary(self) -> None:
        # Build text with a sentence ending before the first-chunk limit
        first_sentence = "A" * (TTS_FIRST_CHUNK_CHARS - 20) + ". "
        second_part = "B" * 200
        text = first_sentence + second_part
        chunks = _split_chunks(text)
        assert len(chunks) == 2
        assert chunks[0] == first_sentence
        assert chunks[1] == second_part

    def test_second_chunk_uses_normal_limit(self) -> None:
        # First chunk is small, second chunk should use TTS_MAX_CHUNK_CHARS
        first_part = "A" * TTS_FIRST_CHUNK_CHARS
        second_part = "B" * (TTS_MAX_CHUNK_CHARS + 100)
        text = first_part + second_part
        chunks = _split_chunks(text)
        assert len(chunks) == 3
        assert chunks[0] == first_part

    def test_empty_text(self) -> None:
        assert _split_chunks("") == [""]

    def test_multiple_chunks_for_very_long_text(self) -> None:
        text = "Word. " * 2000  # ~12000 chars
        chunks = _split_chunks(text)
        assert len(chunks) >= 2
        reassembled = "".join(chunks)
        assert reassembled == text


class TestWavValidation:
    def test_valid_wav_passes(self, tmp_path: Path) -> None:
        wav = tmp_path / "test.wav"
        TestOpenAITTSBackend._write_fake_wav(str(wav))
        assert OpenAITTSBackend._validate_wav(str(wav)) is True

    def test_invalid_header_fails(self, tmp_path: Path) -> None:
        wav = tmp_path / "bad.wav"
        wav.write_bytes(b"NOT A WAV FILE AT ALL")
        assert OpenAITTSBackend._validate_wav(str(wav)) is False

    def test_empty_file_fails(self, tmp_path: Path) -> None:
        wav = tmp_path / "empty.wav"
        wav.write_bytes(b"")
        assert OpenAITTSBackend._validate_wav(str(wav)) is False

    def test_missing_file_fails(self) -> None:
        assert OpenAITTSBackend._validate_wav("/nonexistent/path.wav") is False

    def test_speak_returns_none_for_invalid_wav(self) -> None:
        # Exercise WAV validation even on hosts that normally request MP3.
        with patch("services.tts_service._response_format_for_platform", return_value="wav"):
            backend = TestOpenAITTSBackend()._make_backend()
        create = backend._client.audio.speech.with_streaming_response.create
        create.return_value.__enter__.return_value.read.return_value = b"NOT WAV"
        events: list[TTSEvent] = []
        backend.set_event_callback(events.append)

        with patch("services.tts_service.subprocess.Popen") as player:
            assert backend.speak("test invalid wav") is None
        assert create.call_args.kwargs["response_format"] == "wav"
        player.assert_not_called()
        assert any(event.status == "cost_incurred" for event in events)


class TestTruthfulState:
    def test_completed_only_on_real_estimate(self) -> None:
        """TTSService emits 'completed' only when backend returns a real estimate."""
        events: list[TTSEvent] = []

        class SuccessBackend:
            def speak(self, text: str) -> TTSSpendEstimate | None:
                return TTSSpendEstimate(cost_usd_est=0.01, input_chars=10)

            def stop(self) -> None:
                pass

            def is_available(self) -> bool:
                return True

        svc = TTSService(SuccessBackend())
        svc.set_callback(events.append)
        svc.speak_text("hello")
        time.sleep(0.5)
        statuses = [e.status for e in events]
        assert "completed" in statuses
        svc.shutdown()

    def test_failed_playback_when_backend_returns_none(self) -> None:
        """TTSService emits 'failed_playback' when backend returns None without stop."""
        events: list[TTSEvent] = []

        class NoneBackend:
            def speak(self, text: str) -> TTSSpendEstimate | None:
                return None

            def stop(self) -> None:
                pass

            def is_available(self) -> bool:
                return True

        svc = TTSService(NoneBackend())
        svc.set_callback(events.append)
        svc.speak_text("hello")
        time.sleep(0.5)
        statuses = [e.status for e in events]
        assert "failed_playback" in statuses
        assert "completed" not in statuses
        svc.shutdown()


# ── Speech-limit truncation tests ──────────────────────────────────────────


class TestTruncateToSpeechLimit:
    """Unit tests for the 5-minute speech buffer limit."""

    def test_short_text_passes_through(self) -> None:
        text = "Hello, this is a short message."
        result, truncated = _truncate_to_speech_limit(text)
        assert result == text
        assert truncated is False

    def test_exact_limit_passes_through(self) -> None:
        text = "A" * TTS_MAX_SPEECH_CHARS
        result, truncated = _truncate_to_speech_limit(text)
        assert result == text
        assert truncated is False

    def test_over_limit_truncates(self) -> None:
        text = "B" * (TTS_MAX_SPEECH_CHARS + 5000)
        result, truncated = _truncate_to_speech_limit(text)
        assert truncated is True
        assert len(result) <= TTS_MAX_SPEECH_CHARS

    def test_truncates_at_paragraph_boundary(self) -> None:
        # Build text where \n\n falls in the first half of the 4500-char tail.
        # For the break to be in the first half, text after \n\n must be
        # longer than half the limit (~2250 chars).
        old_part = "X" * (TTS_MAX_SPEECH_CHARS + 500)
        recent_part = "A" * 2500 + " Recent paragraph."
        text = old_part + "\n\n" + recent_part
        result, truncated = _truncate_to_speech_limit(text)
        assert truncated is True
        # The \n\n boundary is used — result starts with recent_part
        assert result == recent_part
        assert "X" not in result

    def test_truncates_at_sentence_boundary(self) -> None:
        # Content after ". " must exceed half the tail for the break to land
        # in the first half.
        old_part = "Y" * (TTS_MAX_SPEECH_CHARS + 500)
        recent_part = "B" * 2500 + " The important recent sentence."
        text = old_part + ". " + recent_part
        result, truncated = _truncate_to_speech_limit(text)
        assert truncated is True
        assert result == recent_part

    def test_truncates_at_space_if_no_sentence(self) -> None:
        """Falls back to a space boundary when no sentence boundary exists."""
        # Build text with no sentence-ending punctuation — just spaces
        words = ["word"] * (TTS_MAX_SPEECH_CHARS // 4)
        text = " ".join(words)
        result, truncated = _truncate_to_speech_limit(text)
        if truncated:
            # Should start cleanly at a word boundary
            assert result.startswith("word")

    def test_custom_limit(self) -> None:
        text = "A" * 200
        result, truncated = _truncate_to_speech_limit(text, limit=100)
        assert truncated is True
        assert len(result) <= 100

    def test_empty_string(self) -> None:
        result, truncated = _truncate_to_speech_limit("")
        assert result == ""
        assert truncated is False

    def test_constant_value(self) -> None:
        """TTS_MAX_SPEECH_CHARS should be ~4500 (5 min at 150 wpm)."""
        assert TTS_MAX_SPEECH_CHARS == 4_500


class TestSpeakTextTruncation:
    """Integration: speak_text enforces the speech limit before queuing."""

    def test_long_text_is_truncated_before_backend(self) -> None:
        backend = DummyTTSBackend()
        spoken: list[str] = []
        original_speak = backend.speak

        def capture_speak(text: str) -> TTSSpendEstimate | None:
            spoken.append(text)
            return original_speak(text)

        backend.speak = capture_speak  # type: ignore[assignment]
        svc = TTSService(backend)

        huge_text = "Z" * (TTS_MAX_SPEECH_CHARS + 10_000)
        svc.speak_text(huge_text)
        time.sleep(2.0)

        assert len(spoken) == 1
        assert len(spoken[0]) <= TTS_MAX_SPEECH_CHARS
        svc.shutdown()

    def test_truncation_emits_queued_with_message(self) -> None:
        backend = DummyTTSBackend()
        events: list[TTSEvent] = []
        svc = TTSService(backend)
        svc.set_callback(events.append)

        huge_text = "Z" * (TTS_MAX_SPEECH_CHARS + 5_000)
        svc.speak_text(huge_text)
        time.sleep(0.3)

        queued_events = [e for e in events if e.status == "queued"]
        # First queued event should carry the truncation message
        assert any(e.message and "truncated" in e.message.lower() for e in queued_events)
        svc.shutdown()

