"""What `clicker-listen` needs from macOS: a hold-to-speak hotkey, the microphone, on-device speech
recognition, and the system voice. Needs the `voice` extra.

The hotkey tap only listens: it sees the key, and every key still reaches the app it was meant for.
Speech is recognised on this Mac or not at all, so what is said never leaves it.
"""

from __future__ import annotations

import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

import AVFoundation as AV
import Foundation
import Quartz
import Speech

HOTKEYS = {"right_option": 61, "left_option": 58}
MAX_SECONDS = 20.0
FINALIZE_SECONDS = 0.8
PERMISSION_SECONDS = 60.0
PRIVACY = "System Settings > Privacy & Security"


class SpeechError(Exception):
    """The microphone or the recogniser failed; the message says what to do."""


def ensure_permissions() -> None:
    """Ask for the microphone and speech recognition now, so the first hold is not spent on prompts."""
    _ensure_microphone()
    _ensure_speech()
    _recognizer()


def _ensure_microphone() -> None:
    status = AV.AVCaptureDevice.authorizationStatusForMediaType_(AV.AVMediaTypeAudio)
    if status == AV.AVAuthorizationStatusAuthorized:
        return
    if status == AV.AVAuthorizationStatusNotDetermined:
        granted: list[bool] = []
        done = threading.Event()
        AV.AVCaptureDevice.requestAccessForMediaType_completionHandler_(
            AV.AVMediaTypeAudio, lambda ok: (granted.append(bool(ok)), done.set())
        )
        _spin(done, PERMISSION_SECONDS)
        if granted == [True]:
            return
    raise SpeechError(f"microphone access is off for this terminal; allow it in {PRIVACY} > Microphone")


def _ensure_speech() -> None:
    authorized = Speech.SFSpeechRecognizerAuthorizationStatusAuthorized
    status = Speech.SFSpeechRecognizer.authorizationStatus()
    if status == Speech.SFSpeechRecognizerAuthorizationStatusNotDetermined:
        answer: list[int] = []
        done = threading.Event()
        Speech.SFSpeechRecognizer.requestAuthorization_(lambda s: (answer.append(s), done.set()))
        _spin(done, PERMISSION_SECONDS)
        status = answer[0] if answer else status
    if status != authorized:
        raise SpeechError(f"speech recognition is off for this terminal; allow it in {PRIVACY} > Speech Recognition")


def _recognizer():
    recognizer = Speech.SFSpeechRecognizer.alloc().initWithLocale_(Foundation.NSLocale.currentLocale())
    if recognizer is None or not recognizer.isAvailable():
        raise SpeechError("speech recognition is unavailable for this Mac's language")
    if not recognizer.supportsOnDeviceRecognition():
        raise SpeechError("this Mac cannot recognise its language on the device; download it under Keyboard > Dictation")
    return recognizer


@dataclass
class Heard:
    text: str = ""
    error: str = ""


def listen_utterance(released: threading.Event, max_seconds: float = MAX_SECONDS) -> str:
    """What is said while the hotkey is held, recognised live, so release only waits for the last words."""
    recognizer = _recognizer()
    request = Speech.SFSpeechAudioBufferRecognitionRequest.alloc().init()
    request.setShouldReportPartialResults_(True)
    request.setRequiresOnDeviceRecognition_(True)
    heard = Heard()
    final = threading.Event()

    def on_result(result, error) -> None:
        if error is not None:
            heard.error = str(error.localizedDescription())
            final.set()
        elif result is not None:
            heard.text = str(result.bestTranscription().formattedString())
            if result.isFinal():
                final.set()

    task = recognizer.recognitionTaskWithRequest_resultHandler_(request, on_result)
    engine = AV.AVAudioEngine.alloc().init()
    microphone = engine.inputNode()
    microphone.installTapOnBus_bufferSize_format_block_(
        0, 1024, microphone.outputFormatForBus_(0), lambda buffer, _when: request.appendAudioPCMBuffer_(buffer)
    )
    engine.prepare()
    started, error = engine.startAndReturnError_(None)
    if not started:
        microphone.removeTapOnBus_(0)
        task.cancel()
        raise SpeechError(f"the microphone did not start: {error.localizedDescription() if error else 'no reason given'}")
    deadline = time.monotonic() + max_seconds
    try:
        while not released.is_set() and time.monotonic() < deadline:
            _pump()
    finally:
        engine.stop()
        microphone.removeTapOnBus_(0)
        request.endAudio()
    _spin(final, FINALIZE_SECONDS)
    task.cancel()
    if text := heard.text.strip():
        return text
    raise SpeechError(f"nothing was recognised{f' ({heard.error})' if heard.error else ''}; hold the key while you speak")


def run_hotkey_tap(hotkey: str, on_press: Callable[[], None], on_release: Callable[[], None]) -> None:
    """Call `on_press` and `on_release` as the hotkey goes down and up, forever. The tap only
    listens, and needs Input Monitoring for this terminal."""
    if hotkey not in HOTKEYS:
        raise ValueError(f"unknown hotkey {hotkey!r}; choose one of {', '.join(HOTKEYS)}")
    keycode, held = HOTKEYS[hotkey], False

    def on_event(_proxy, kind, event, _refcon):
        nonlocal held
        if kind in (Quartz.kCGEventTapDisabledByTimeout, Quartz.kCGEventTapDisabledByUserInput):
            Quartz.CGEventTapEnable(tap, True)
        elif Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventKeycode) == keycode:
            down = bool(Quartz.CGEventGetFlags(event) & Quartz.kCGEventFlagMaskAlternate)
            if down != held:
                held = down
                (on_press if down else on_release)()
        return event

    tap = _tap(on_event)
    if tap is None:
        raise RuntimeError(f"no keyboard tap; allow Input Monitoring for this terminal in {PRIVACY}")
    source = Quartz.CFMachPortCreateRunLoopSource(None, tap, 0)
    Quartz.CFRunLoopAddSource(Quartz.CFRunLoopGetCurrent(), source, Quartz.kCFRunLoopCommonModes)
    Quartz.CGEventTapEnable(tap, True)
    Quartz.CFRunLoopRun()


def _tap(on_event):
    return Quartz.CGEventTapCreate(
        Quartz.kCGSessionEventTap,
        Quartz.kCGHeadInsertEventTap,
        Quartz.kCGEventTapOptionListenOnly,
        Quartz.CGEventMaskBit(Quartz.kCGEventFlagsChanged),
        on_event,
        None,
    )


def speak(text: str) -> None:
    if text.strip():
        subprocess.run(["say", text], check=False)


def beep() -> None:
    subprocess.run(["afplay", "/System/Library/Sounds/Tink.aiff"], check=False)


def _pump() -> None:
    Foundation.NSRunLoop.currentRunLoop().runUntilDate_(Foundation.NSDate.dateWithTimeIntervalSinceNow_(0.05))


def _spin(done: threading.Event, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while not done.is_set() and time.monotonic() < deadline:
        _pump()
