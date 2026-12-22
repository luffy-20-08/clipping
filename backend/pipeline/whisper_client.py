"""
Whisper Client module for Hookline pipeline.
Leverages faster-whisper with automatic CUDA/CPU acceleration, robust CUDA validation,
and word-level timestamps.
"""

import time
import threading
import os
import sys
import logging
import math
import subprocess
from pathlib import Path
from typing import Dict, Any, List, Optional, Union, Callable
import numpy as np
from scipy.io import wavfile
from scipy.signal import resample_poly

# DLL directory setup for NVIDIA CUDA/cuBLAS/cuDNN before importing faster_whisper/ctranslate2 on Windows
if sys.platform == "win32" and hasattr(os, "add_dll_directory"):
    _added_dll_dirs = set()
    _prefixes_to_check = [sys.prefix]
    if hasattr(sys, "base_prefix") and sys.base_prefix not in _prefixes_to_check:
        _prefixes_to_check.append(sys.base_prefix)

    for _pfx in _prefixes_to_check:
        _site_pkgs = Path(_pfx) / "Lib" / "site-packages"
        if _site_pkgs.is_dir():
            _nvidia_dir = _site_pkgs / "nvidia"
            if _nvidia_dir.is_dir():
                for _bin_candidate in _nvidia_dir.glob("*/bin"):
                    if _bin_candidate.is_dir():
                        _added_dll_dirs.add(str(_bin_candidate.resolve()))
            _torch_lib = _site_pkgs / "torch" / "lib"
            if _torch_lib.is_dir():
                _added_dll_dirs.add(str(_torch_lib.resolve()))

    for _env_k in ("CUDA_PATH", "CUDA_PATH_V12_4", "CUDA_PATH_V12_3", "CUDA_PATH_V12_2", "CUDA_PATH_V12_1", "CUDA_PATH_V12_0", "CUDA_PATH_V11_8"):
        _cuda_val = os.environ.get(_env_k)
        if _cuda_val:
            _cuda_bin = Path(_cuda_val) / "bin"
            if _cuda_bin.is_dir():
                _added_dll_dirs.add(str(_cuda_bin.resolve()))

    _cuda_toolkit_base = Path(r"C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA")
    if _cuda_toolkit_base.is_dir():
        for _ver_dir in _cuda_toolkit_base.glob("*/bin"):
            if _ver_dir.is_dir():
                _added_dll_dirs.add(str(_ver_dir.resolve()))

    for _d in _added_dll_dirs:
        try:
            os.add_dll_directory(_d)
        except Exception:
            pass
        if _d not in os.environ.get("PATH", ""):
            os.environ["PATH"] = _d + os.pathsep + os.environ.get("PATH", "")

import ctranslate2
import faster_whisper.audio
from faster_whisper import WhisperModel

from core.config import CAPTION_LANGUAGE, WHISPER_LANGUAGE

# Hindi / Hinglish speech: decoding as English with a Hinglish example as the prompt makes Whisper
# write the words as spoken, in Latin letters. Measured on a Mythpat GTA 6 stream: plain English
# decoding translated it ("I feel like this is my feeling"), Hindi decoding gave broken Devanagari
# and was 5-20x slower; this gave "Ye mera feeling hai. Mujhe mountain area mein bhi jaana hai."
# A word list, not sentences: given sentences, Whisper sometimes wrote them out as if they were said
# ("Haan bhai, kitna accha lag raha hai" x3 on a quiet start) and ran 3-5x slower.
HINGLISH_PROMPT = "haan bhai yaar matlab accha theek hai kya nahi mujhe tum log dekho chalo bahut"
HINGLISH_LANGS = {"hi", "ur", "pa", "mr", "gu", "bn", "ne"}   # what Hinglish speech is detected as

logger = logging.getLogger("autoshorts.whisper_client")


def _notify_progress(callback: Optional[Callable], current_sec: float, total_sec: float) -> None:
    """Dispatches transcription progress to callback in versatile formats."""
    if not callback:
        return
    pct = min(100.0, round((current_sec / total_sec) * 100.0, 1)) if total_sec > 0 else 0.0
    stage_msg = f"Transcribing audio: {pct:.0f}% ({int(current_sec)}s / {int(total_sec)}s)..."
    payload = {
        "pct": pct,
        "current_sec": round(current_sec, 2),
        "total_sec": round(total_sec, 2),
        "stage": stage_msg,
    }
    try:
        callback(payload)
    except TypeError:
        try:
            callback(pct, stage_msg)
        except TypeError:
            try:
                callback(pct)
            except Exception:
                pass
    except Exception as e:
        logger.debug(f"Progress notification callback error: {e}")


def resolve_whisper_language(language: Optional[str] = None) -> Optional[str]:
    """
    Resolves Whisper language code.
    If language or WHISPER_LANGUAGE is 'auto', returns None for auto-detection.
    Otherwise defaults to 'en' (English) to stop misidentifying long music intros as 'nn'.
    """
    chosen = language if language is not None else WHISPER_LANGUAGE
    if not chosen or str(chosen).lower().strip() in ("auto", "none", ""):
        return None
    return str(chosen).lower().strip()



def _ping_until_first_segment(progress_callback, audio_dur: float) -> threading.Event:
    """
    Before its first segment, faster-whisper runs voice detection over the whole audio (about
    15 s an hour, more while live sessions share the CPU/GPU), which the 120 s no-progress
    watchdog took for a hang on long videos. This pings progress every 20 s meanwhile, for at
    most 60 s + 90 s per hour of audio, so a real hang still trips the watchdog.
    """
    stop = threading.Event()
    if not progress_callback:
        return stop
    budget = 60.0 + 90.0 * audio_dur / 3600.0

    def run():
        t0 = time.time()
        while not stop.wait(20.0) and time.time() - t0 < budget:
            try:
                _notify_progress(progress_callback, 0.0, audio_dur)
            except Exception:
                return
    threading.Thread(target=run, daemon=True).start()
    return stop

def _load_audio_waveform(audio_path: str, target_sr: int = 16000) -> np.ndarray:
    """
    Loads audio file as a 1D float32 numpy array normalized to [-1.0, 1.0] at target_sr (16kHz).
    If sample rate is not 16kHz (e.g. 44.1kHz or 48kHz from yt-dlp or raw stream),
    applies polyphase resampling so Whisper doesn't experience 2.75x slow-motion time dilation.
    """
    try:
        sr, data = wavfile.read(audio_path)
        if data.ndim > 1:
            data = data.mean(axis=1)
        if data.dtype == np.int16:
            data = data.astype(np.float32) / 32768.0
        elif data.dtype == np.int32:
            data = data.astype(np.float32) / 2147483648.0
        else:
            data = data.astype(np.float32)

        if sr != target_sr and len(data) > 0:
            gcd = math.gcd(target_sr, sr)
            data = resample_poly(data, target_sr // gcd, sr // gcd).astype(np.float32)
            logger.info(f"Resampled audio from {sr}Hz to {target_sr}Hz ({len(data)} samples, {len(data)/target_sr:.2f}s)")
        return data
    except Exception as e:
        logger.debug(f"Direct WAV read/resample failed ({e}), using FFmpeg pipe to decode audio...")
        cmd = [
            "ffmpeg", "-nostdin", "-threads", "0", "-i", str(audio_path),
            "-f", "s16le", "-ac", "1", "-acodec", "pcm_s16le", "-ar", str(target_sr), "-"
        ]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True)
        data = np.frombuffer(res.stdout, np.int16).astype(np.float32) / 32768.0
        return data


# Monkey-patch faster_whisper.audio.decode_audio to support modern PyAV (av >= 12.0)
def _safe_decode_audio(input_file: Union[str, Any], sampling_rate: int = 16000, split_stereo: bool = False) -> np.ndarray:
    return _load_audio_waveform(str(input_file), target_sr=sampling_rate)

faster_whisper.audio.decode_audio = _safe_decode_audio


class WhisperClient:
    """
    Singleton-capable manager for faster-whisper models with GPU/CPU fallback and word timestamps.
    """

    _models: Dict[str, WhisperModel] = {}
    _device_validated: Optional[tuple[str, str]] = None

    @classmethod
    def get_preferred_device_and_type(cls) -> tuple[str, str]:
        """
        Determines the optimal device ('cuda' or 'cpu') and compute_type ('float16' or 'int8').
        Probes CUDA functionality to ensure required DLLs (e.g. cublas) are present.
        """
        if cls._device_validated is not None:
            return cls._device_validated

        try:
            if ctranslate2.get_cuda_device_count() > 0:
                logger.info("NVIDIA CUDA validated with float16 acceleration.")
                cls._device_validated = ("cuda", "float16")
                return cls._device_validated
            else:
                e_no_cuda = RuntimeError("No CUDA devices detected via ctranslate2.")
                logger.warning(f"CUDA execution error ({type(e_no_cuda).__name__}: {e_no_cuda}). Falling back to faster CPU model...")
                logger.warning("GPU unavailable, using faster CPU model")
        except Exception as e:
            logger.warning(f"CUDA execution error ({type(e).__name__}: {e}). Falling back to faster CPU model...")
            logger.warning("GPU unavailable, using faster CPU model")

        cls._device_validated = ("cpu", "int8")
        return cls._device_validated

    @staticmethod
    def _is_missing_cache_error(err: Exception) -> bool:
        name = type(err).__name__.lower()
        msg = str(err).lower()
        if any(k in name for k in ("localentrynotfound", "offline", "filenotfound")):
            return True
        return any(
            k in msg
            for k in (
                "local_files_only",
                "offline",
                "not cached",
                "cannot find",
                "no such file",
                "snapshot",
                "unable to open file",
                "model.bin",
                "huggingface",
            )
        )

    @classmethod
    def get_model(
        cls,
        model_size: str = "base",
        device: Optional[str] = "cuda",
        compute_type: Optional[str] = "float16",
        local_files_only: bool = False,
    ) -> WhisperModel:
        """
        Retrieves or initializes a cached WhisperModel instance with automatic GPU/CPU fallback.
        When local_files_only=True or HF_HUB_OFFLINE=1, forces zero network calls during load.
        """
        device = device or "cuda"
        compute_type = compute_type or "float16"
        offline = bool(local_files_only or os.getenv("HF_HUB_OFFLINE") == "1")

        cache_key = f"{model_size}_{device}_{compute_type}"
        if cache_key in cls._models:
            return cls._models[cache_key]

        logger.info(
            f"Loading faster-whisper model '{model_size}' on {device} ({compute_type}, offline={offline})..."
        )
        prev_offline = os.environ.get("HF_HUB_OFFLINE")
        if offline:
            os.environ["HF_HUB_OFFLINE"] = "1"
        try:
            load_kwargs: Dict[str, Any] = {"device": device, "compute_type": compute_type}
            if offline:
                load_kwargs["local_files_only"] = True
            model = WhisperModel(model_size, **load_kwargs)
            cls._models[cache_key] = model
            return model
        except Exception as e:
            if offline and cls._is_missing_cache_error(e) and device != "cuda":
                raise RuntimeError(
                    "Whisper model not cached locally (offline mode); download weights or run once while online."
                ) from e
            if device == "cuda":
                logger.warning(f"CUDA execution error ({type(e).__name__}: {e}). Falling back to faster CPU model...")
                logger.warning("GPU unavailable, using faster CPU model")
                cls._device_validated = ("cpu", "int8")
                fallback_key = "base_cpu_int8"
                if fallback_key in cls._models:
                    return cls._models[fallback_key]
                logger.info("Loading fallback faster-whisper model 'base' on cpu (int8)...")
                try:
                    fb_kwargs: Dict[str, Any] = {"device": "cpu", "compute_type": "int8"}
                    if offline:
                        fb_kwargs["local_files_only"] = True
                    fallback_model = WhisperModel("base", **fb_kwargs)
                    cls._models[fallback_key] = fallback_model
                    return fallback_model
                except Exception as fb_err:
                    if offline:
                        raise RuntimeError(
                            "Whisper model not cached locally (offline mode); download weights or run once while online."
                        ) from fb_err
                    raise
            if offline:
                raise RuntimeError(
                    "Whisper model not cached locally (offline mode); download weights or run once while online."
                ) from e
            raise
        finally:
            if offline:
                if prev_offline is None:
                    os.environ.pop("HF_HUB_OFFLINE", None)
                else:
                    os.environ["HF_HUB_OFFLINE"] = prev_offline

    @classmethod
    def transcribe(
        cls,
        audio_path: str,
        model_size: str = "base",
        language: Optional[str] = None,
        initial_prompt: Optional[str] = None,
        progress_callback: Optional[Callable] = None,
        caption_language: Optional[str] = None,
        local_files_only: bool = False,
    ) -> Dict[str, Any]:
        """
        Transcribes audio file with word-level timestamps and progress reporting.

        Args:
            audio_path: Path to the 16kHz mono WAV or audio file.
            model_size: Size of the model ('base', 'small', 'medium', etc.).
            language: Optional 2-letter language code (e.g. 'en'). Auto-detected if None.
            initial_prompt: Optional prompt to guide vocabulary/punctuation.
            progress_callback: Optional callback receiving segment progress (% of audio processed).

        Returns:
            dict containing:
                - 'segments': list of segment dicts with id, start, end, text, words
                - 'full_text': str of joined transcription
                - 'language': detected or provided language
                - 'duration': total duration
        """
        audio_file = Path(audio_path).resolve()
        if not audio_file.exists():
            raise FileNotFoundError(f"Audio file not found: {audio_path}")

        # Load waveform directly as float32 array resampled to 16kHz
        waveform = _load_audio_waveform(str(audio_file), target_sr=16000)
        audio_dur = round(len(waveform) / 16000.0, 2)

        # Check against video/audio media duration via ffprobe
        try:
            from pipeline.audio_extractor import get_media_duration
            media_dur = round(get_media_duration(str(audio_file)), 2)
        except Exception:
            media_dur = 0.0

        logger.info(f"Audio duration validation: Media={media_dur:.1f}s, Resampled 16kHz Audio={audio_dur:.1f}s")
        if media_dur > 0 and abs(audio_dur - media_dur) / media_dur > 0.02:
            logger.warning(
                f"Audio duration mismatch detected! Media length is {media_dur:.1f}s "
                f"but extracted 16kHz audio length is {audio_dur:.1f}s (diff: {abs(audio_dur - media_dur):.1f}s > 2%)."
            )

        model = cls.get_model(model_size=model_size, local_files_only=local_files_only)
        lang_code = resolve_whisper_language(language)
        mode = str(caption_language or CAPTION_LANGUAGE or "auto").lower().strip()
        hinglish = mode == "hinglish"
        if mode == "auto" and language is None:
            try:   # a quick look at which language is spoken, on 10 min samples (the VAD over a
                # whole multi-hour waveform took 17 s an hour and starved the progress watchdog)
                win = 16000 * 600
                det, prob = None, 0.0
                for at in sorted({0, max(0, len(waveform) // 2 - win // 2)}):
                    d, pr, _ = model.detect_language(audio=waveform[at:at + win], vad_filter=True,
                                                     language_detection_segments=2)
                    if pr > prob:
                        det, prob = d, pr
                    if prob >= 0.5:
                        break
                hinglish = det in HINGLISH_LANGS and prob >= 0.5
                if hinglish:
                    logger.info(f"Detected {det} speech ({prob:.2f}): writing captions in Hinglish")
            except Exception as e_det:
                logger.debug(f"Language check skipped: {e_det}")
        hint_words = None
        if hinglish:
            lang_code = "en"
            initial_prompt = f"{HINGLISH_PROMPT} {initial_prompt}".strip() if initial_prompt else HINGLISH_PROMPT
            # initial_prompt only reaches the first 30 s window (previous-text conditioning is off
            # against repetition loops); hotwords are added to every window, so it stays Hinglish.
            hint_words = HINGLISH_PROMPT

        logger.info(
            f"Transcribing audio: {audio_file.name} ({audio_dur}s, model={model_size}, "
            f"language='{lang_code or 'auto'}', condition_on_previous_text=False)"
        )

        vad_params_pass1 = dict(
            threshold=0.6,
            min_silence_duration_ms=500,
            min_speech_duration_ms=250,
            speech_pad_ms=400,
        )

        stop_ping = _ping_until_first_segment(progress_callback, audio_dur)
        try:
            segments_gen, info = model.transcribe(
                waveform,
                beam_size=5,
                word_timestamps=True,
                language=lang_code,
                condition_on_previous_text=False,
                vad_filter=True,
                vad_parameters=vad_params_pass1,
                no_speech_threshold=0.6,
                initial_prompt=initial_prompt,
                hotwords=hint_words,
            )
            segments_list = []
            for seg in segments_gen:
                stop_ping.set()
                segments_list.append(seg)
                if progress_callback:
                    _notify_progress(progress_callback, seg.end, audio_dur)
        except Exception as run_err:
            stop_ping.set()
            if "cublas" in str(run_err).lower() or "cuda" in str(run_err).lower() or "cudnn" in str(run_err).lower():
                logger.warning(f"CUDA execution error ({type(run_err).__name__}: {run_err}). Falling back to faster CPU model...")
                logger.warning("GPU unavailable, using faster CPU model")
                cls._device_validated = ("cpu", "int8")
                model_size = "base"
                model = cls.get_model(
                    model_size="base",
                    device="cpu",
                    compute_type="int8",
                    local_files_only=local_files_only,
                )
                segments_gen, info = model.transcribe(
                    waveform,
                    beam_size=5,
                    word_timestamps=True,
                    language=lang_code,
                    condition_on_previous_text=False,
                    vad_filter=True,
                    vad_parameters=vad_params_pass1,
                    no_speech_threshold=0.6,
                    initial_prompt=initial_prompt,
                    hotwords=hint_words,
                )
                segments_list = []
                for seg in segments_gen:
                    segments_list.append(seg)
                    if progress_callback:
                        _notify_progress(progress_callback, seg.end, audio_dur)
            else:
                raise

        stop_ping.set()
        # Check total words in primary pass
        total_words_count = sum(len(seg.words or []) for seg in segments_list)

        # Retry fallback: if result has 0 words, retry once with sensitive VAD threshold=0.4
        if total_words_count == 0:
            logger.warning(
                f"Whisper primary pass returned 0 words (VAD threshold=0.6, lang='{lang_code or 'auto'}'). "
                f"Retrying fallback with sensitive VAD threshold=0.4 and condition_on_previous_text=False..."
            )
            vad_params_pass2 = dict(
                threshold=0.4,
                min_silence_duration_ms=500,
                min_speech_duration_ms=250,
                speech_pad_ms=400,
            )
            try:
                segments_gen2, info2 = model.transcribe(
                    waveform,
                    beam_size=5,
                    word_timestamps=True,
                    language=lang_code,
                    condition_on_previous_text=False,
                    vad_filter=True,
                    vad_parameters=vad_params_pass2,
                    no_speech_threshold=0.6,
                    initial_prompt=initial_prompt,
                    hotwords=hint_words,
                )
                segments_list = []
                for seg in segments_gen2:
                    segments_list.append(seg)
                    if progress_callback:
                        _notify_progress(progress_callback, seg.end, audio_dur)
                info = info2
                total_words_count = sum(len(seg.words or []) for seg in segments_list)
            except Exception as e_retry:
                logger.warning(f"Whisper fallback pass error: {e_retry}")

            if total_words_count == 0:
                logger.warning(
                    f"Whisper returned 0 words after retry fallback for {audio_file.name}. "
                    "Continuing pipeline without failing the job."
                )

        if progress_callback and audio_dur > 0:
            _notify_progress(progress_callback, audio_dur, audio_dur)

        formatted_segments: List[Dict[str, Any]] = []
        all_words_flat: List[Dict[str, Any]] = []
        full_text_pieces: List[str] = []

        for i, seg in enumerate(segments_list):
            seg_text = seg.text.strip()
            if seg_text:
                full_text_pieces.append(seg_text)

            words_data: List[Dict[str, Any]] = []
            if seg.words:
                for w in seg.words:
                    clean_word = w.word.strip()
                    if clean_word:
                        w_item = {
                            "word": clean_word,
                            "start": round(w.start, 2),
                            "end": round(w.end, 2),
                            "probability": round(w.probability, 3) if hasattr(w, "probability") else 1.0,
                        }
                        words_data.append(w_item)
                        all_words_flat.append(w_item)

            formatted_segments.append({
                "id": i,
                "start": round(seg.start, 2),
                "end": round(seg.end, 2),
                "text": seg_text,
                "words": words_data,
            })

        if hinglish:
            # The lowercase word-list hint drops some capitals: start each sentence with one again.
            cap_next = True
            for w in all_words_flat:
                txt = str(w.get("word", ""))
                core = txt.lstrip()
                if cap_next and core[:1].isalpha():
                    w["word"] = txt[: len(txt) - len(core)] + core[:1].upper() + core[1:]
                cap_next = core.rstrip().endswith((".", "!", "?"))
        full_text = " ".join(full_text_pieces)
        detected_lang = getattr(info, "language", lang_code or "en")
        total_duration = round(getattr(info, "duration", audio_dur), 2)
        if total_duration <= 0:
            total_duration = audio_dur

        logger.info(
            f"Transcription complete: {len(formatted_segments)} segments, {len(all_words_flat)} words, "
            f"detected language='{detected_lang}' (duration={total_duration}s)"
        )

        return {
            "segments": formatted_segments,
            "words": all_words_flat,
            "full_text": full_text,
            "language": detected_lang,
            "duration": total_duration,
        }


def transcribe_audio(
    audio_path: str,
    model_size: str = "base",
    language: Optional[str] = None,
    progress_callback: Optional[Callable] = None,
    local_files_only: bool = False,
) -> Dict[str, Any]:
    """
    Convenience function matching the pipeline specification.
    """
    return WhisperClient.transcribe(
        audio_path=audio_path,
        model_size=model_size,
        language=language,
        progress_callback=progress_callback,
        local_files_only=local_files_only,
    )


class LocalTranscriber:
    """
    Local faster-whisper transcriber with GPU acceleration and automatic CPU fallback.
    """

    def __init__(
        self,
        model_size: str = "small",
        compute_type: str = "float16",
        device: str = "cuda",
        local_files_only: bool = False,
    ):
        self.requested_model_size = model_size
        self.compute_type = compute_type
        self.device = device or "cuda"
        self.model_size = model_size
        self.local_files_only = bool(local_files_only)

        try:
            cuda_count = ctranslate2.get_cuda_device_count()
            if cuda_count <= 0:
                raise RuntimeError("No CUDA devices detected via ctranslate2.")

            self._model = WhisperClient.get_model(
                model_size=self.model_size,
                device="cuda",
                compute_type=self.compute_type,
                local_files_only=self.local_files_only,
            )
            if WhisperClient._device_validated and WhisperClient._device_validated[0] == "cpu":
                self.device = "cpu"
                self.model_size = "base"
                self.compute_type = "int8"
            else:
                logger.info(f"LocalTranscriber initialized on CUDA ({self.model_size}, {self.compute_type})")
        except Exception as e:
            logger.warning(f"CUDA execution error ({type(e).__name__}: {e}). Falling back to faster CPU model...")
            logger.warning("GPU unavailable, using faster CPU model")
            self.device = "cpu"
            self.model_size = "base"
            self.compute_type = "int8"
            self._model = WhisperClient.get_model(
                model_size="base",
                device="cpu",
                compute_type="int8",
                local_files_only=self.local_files_only,
            )

    def transcribe(
        self,
        audio_path: str,
        model_size: Optional[str] = None,
        language: Optional[str] = None,
        initial_prompt: Optional[str] = None,
        progress_callback: Optional[Callable] = None,
        caption_language: Optional[str] = None,
        local_files_only: bool = False,
    ) -> Dict[str, Any]:
        """
        Transcribes audio using the configured model size and reports segment progress.
        """
        active_model = self.model_size if self.device == "cpu" else (model_size or self.model_size)
        return WhisperClient.transcribe(
            audio_path=audio_path,
            model_size=active_model,
            language=language,
            initial_prompt=initial_prompt,
            progress_callback=progress_callback,
            caption_language=caption_language,
            local_files_only=bool(local_files_only or self.local_files_only),
        )


def get_whisper_client(
    model_size: str = "small",
    compute_type: str = "float16",
    local_files_only: bool = False,
) -> LocalTranscriber:
    """Factory helper returning a LocalTranscriber instance configured for CUDA with CPU fallback."""
    return LocalTranscriber(
        model_size=model_size,
        compute_type=compute_type,
        device="cuda",
        local_files_only=local_files_only,
    )

