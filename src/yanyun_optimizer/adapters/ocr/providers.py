"""Pluggable passive local OCR providers (RapidOCR ONNX, Windows offline WinRT OCR, Disabled).

Zero network access, zero game-window capture, zero input simulation: every provider operates
strictly on user-submitted image bytes passed in from manual upload or clipboard paste.
"""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from yanyun_optimizer.adapters.ocr.models import (
    OcrEngineStatus,
    OcrProvider,
    OcrRawResult,
    OcrTextBox,
)

_WINDOWS_OCR_PS_SCRIPT = r"""
param([string]$ImagePath)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
function Await-WinRT($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}
$tStream = [type](
    'Windows.Storage.Streams.InMemoryRandomAccessStream, ' +
    'Windows.Storage.Streams, ContentType=WindowsRuntime'
)
$tWriter = [type](
    'Windows.Storage.Streams.DataWriter, ' +
    'Windows.Storage.Streams, ContentType=WindowsRuntime'
)
$tDec = [type](
    'Windows.Graphics.Imaging.BitmapDecoder, ' +
    'Windows.Graphics.Imaging, ContentType=WindowsRuntime'
)
$tBmp = [type](
    'Windows.Graphics.Imaging.SoftwareBitmap, ' +
    'Windows.Graphics.Imaging, ContentType=WindowsRuntime'
)
$tOcr = [type](
    'Windows.Media.Ocr.OcrEngine, ' +
    'Windows.Foundation, ContentType=WindowsRuntime'
)
$tRes = [type](
    'Windows.Media.Ocr.OcrResult, ' +
    'Windows.Foundation, ContentType=WindowsRuntime'
)
$null = [type](
    'Windows.Globalization.Language, ' +
    'Windows.Globalization, ContentType=WindowsRuntime'
)

$langs = $tOcr::AvailableRecognizerLanguages
$zhLang = $langs | Where-Object { $_.LanguageTag -like 'zh-Hans*' } | Select-Object -First 1
if ($null -eq $zhLang) {
    $engine = $tOcr::TryCreateFromUserProfileLanguages()
} else {
    $engine = $tOcr::TryCreateFromLanguage($zhLang)
}
if ($null -eq $engine) {
    throw 'WINDOWS_OCR_ENGINE_UNAVAILABLE'
}

$bytes = [System.IO.File]::ReadAllBytes($ImagePath)
$stream = [Activator]::CreateInstance($tStream)
$writer = [Activator]::CreateInstance($tWriter, @($stream.GetOutputStreamAt(0)))
$writer.WriteBytes($bytes)
$null = Await-WinRT ($writer.StoreAsync()) ([uint32])
$stream.Seek(0)
$decoder = Await-WinRT ($tDec::CreateAsync($stream)) $tDec
$bitmap = Await-WinRT ($decoder.GetSoftwareBitmapAsync()) $tBmp
$result = Await-WinRT ($engine.RecognizeAsync($bitmap)) $tRes

$boxes = @()
foreach ($line in $result.Lines) {
    $minX = 1e9; $minY = 1e9; $maxX = 0.0; $maxY = 0.0
    foreach ($word in $line.Words) {
        $r = $word.BoundingRect
        if ($r.X -lt $minX) { $minX = $r.X }
        if ($r.Y -lt $minY) { $minY = $r.Y }
        if (($r.X + $r.Width) -gt $maxX) { $maxX = $r.X + $r.Width }
        if (($r.Y + $r.Height) -gt $maxY) { $maxY = $r.Y + $r.Height }
    }
    if ($minX -gt 1e8) { $minX = 0.0; $minY = 0.0 }
    $boxes += [PSCustomObject]@{
        text = $line.Text
        bbox = @([double]$minX, [double]$minY, [double]$maxX, [double]$maxY)
        confidence = 0.90
    }
}
$stream.Dispose()
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
ConvertTo-Json -InputObject $boxes -Depth 4 -Compress
"""


class DisabledOcrProvider:
    """Explicitly disabled OCR provider preserving full manual-entry workflow (AC-008)."""

    def __init__(self, reason: str = "OCR_DISABLED_BY_CONFIG") -> None:
        self._reason = reason

    def status(self) -> OcrEngineStatus:
        return OcrEngineStatus(available=False, provider_name="disabled", reason=self._reason)

    def recognize_image(self, image_bytes: bytes) -> OcrRawResult:
        return OcrRawResult(
            ocr_available=False,
            provider_name="disabled",
            provider_reason=self._reason,
        )


class RapidOcrProvider:
    """Local CPU RapidOCR ONNX provider (enabled when `rapidocr-onnxruntime` is installed)."""

    def __init__(self) -> None:
        self._engine: Any = None
        self._checked = False
        self._available = False
        self._reason = ""

    def _probe(self) -> None:
        if self._checked:
            return
        self._checked = True
        try:
            mod = importlib.import_module("rapidocr_onnxruntime")
            self._engine = mod.RapidOCR()
            self._available = True
            self._reason = "rapidocr_onnxruntime_ready"
        except Exception as exc:  # noqa: BLE001
            self._available = False
            py_ver = f"{sys.version_info.major}.{sys.version_info.minor}"
            self._reason = f"RAPIDOCR_NOT_INSTALLED_ON_PY{py_ver}:{type(exc).__name__}"

    def status(self) -> OcrEngineStatus:
        self._probe()
        return OcrEngineStatus(
            available=self._available,
            provider_name="rapidocr_onnxruntime",
            reason=self._reason,
        )

    def recognize_image(self, image_bytes: bytes) -> OcrRawResult:
        self._probe()
        if not self._available or self._engine is None:
            return OcrRawResult(
                ocr_available=False,
                provider_name="rapidocr_onnxruntime",
                provider_reason=self._reason,
            )
        try:
            res, _ = self._engine(image_bytes)
            boxes: list[OcrTextBox] = []
            if res:
                for item in res:
                    quad, text, score = item[0], str(item[1]), float(item[2])
                    xs = [float(p[0]) for p in quad]
                    ys = [float(p[1]) for p in quad]
                    boxes.append(
                        OcrTextBox(
                            text=text,
                            bbox=(min(xs), min(ys), max(xs), max(ys)),
                            confidence=score,
                        )
                    )
            return OcrRawResult(
                ocr_available=True,
                provider_name="rapidocr_onnxruntime",
                provider_reason=self._reason,
                boxes=tuple(boxes),
                raw_lines=tuple(b.text for b in boxes),
            )
        except Exception as exc:  # noqa: BLE001
            return OcrRawResult(
                ocr_available=False,
                provider_name="rapidocr_onnxruntime",
                provider_reason=f"RAPIDOCR_RUNTIME_ERROR:{type(exc).__name__}",
            )


class WindowsOcrProvider:
    """Built-in Windows 10/11 offline WinRT OCR (`zh-Hans-CN`) on user-submitted image file."""

    def __init__(self) -> None:
        self._checked = False
        self._available = False
        self._reason = ""

    def _probe(self) -> None:
        if self._checked:
            return
        self._checked = True
        if os.name != "nt":
            self._available = False
            self._reason = "NON_WINDOWS_PLATFORM"
            return
        try:
            probe_cmd = (
                "Add-Type -AssemblyName System.Runtime.WindowsRuntime; "
                "[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] "
                "| Out-Null; "
                "$langs = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages; "
                "($langs | ForEach-Object { $_.LanguageTag }) -join ','"
            )
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", probe_cmd],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=8,
                check=False,
            )
            langs = [x.strip() for x in proc.stdout.strip().split(",") if x.strip()]
            if proc.returncode == 0 and langs:
                self._available = True
                self._reason = f"windows_winrt_offline_ocr({','.join(langs)})"
            else:
                self._available = False
                self._reason = "WINDOWS_OCR_NO_LANGUAGE_PACK"
        except Exception as exc:  # noqa: BLE001
            self._available = False
            self._reason = f"WINDOWS_OCR_PROBE_FAILED:{type(exc).__name__}"

    def status(self) -> OcrEngineStatus:
        self._probe()
        return OcrEngineStatus(
            available=self._available,
            provider_name="windows_winrt_ocr",
            reason=self._reason,
        )

    def recognize_image(self, image_bytes: bytes) -> OcrRawResult:
        self._probe()
        if not self._available:
            return OcrRawResult(
                ocr_available=False,
                provider_name="windows_winrt_ocr",
                provider_reason=self._reason,
            )
        tmp_img: Path | None = None
        tmp_ps: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf_img:
                tf_img.write(image_bytes)
                tmp_img = Path(tf_img.name)
            with tempfile.NamedTemporaryFile(
                suffix=".ps1", mode="w", encoding="utf-8", delete=False
            ) as tf_ps:
                tf_ps.write(_WINDOWS_OCR_PS_SCRIPT)
                tmp_ps = Path(tf_ps.name)

            proc = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(tmp_ps),
                    "-ImagePath",
                    str(tmp_img),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
                check=False,
            )
            if proc.returncode != 0:
                return OcrRawResult(
                    ocr_available=False,
                    provider_name="windows_winrt_ocr",
                    provider_reason=f"WINDOWS_OCR_EXEC_FAILED:{proc.stderr.strip()[:120]}",
                )
            stdout = proc.stdout.strip()
            parsed = json.loads(stdout) if stdout else []
            if isinstance(parsed, dict):
                parsed = [parsed]
            boxes = tuple(
                OcrTextBox(
                    text=str(item["text"]),
                    bbox=(
                        float(item["bbox"][0]),
                        float(item["bbox"][1]),
                        float(item["bbox"][2]),
                        float(item["bbox"][3]),
                    ),
                    confidence=float(item.get("confidence", 0.90)),
                )
                for item in parsed
                if isinstance(item, dict) and str(item.get("text", "")).strip()
            )
            return OcrRawResult(
                ocr_available=True,
                provider_name="windows_winrt_ocr",
                provider_reason=self._reason,
                boxes=boxes,
                raw_lines=tuple(b.text for b in boxes),
            )
        except Exception as exc:  # noqa: BLE001
            return OcrRawResult(
                ocr_available=False,
                provider_name="windows_winrt_ocr",
                provider_reason=f"WINDOWS_OCR_RUNTIME_ERROR:{type(exc).__name__}",
            )
        finally:
            if tmp_img is not None:
                tmp_img.unlink(missing_ok=True)
            if tmp_ps is not None:
                tmp_ps.unlink(missing_ok=True)


class CompositeOcrProvider:
    """Tries local offline providers in priority order; degrades cleanly if all unavailable."""

    def __init__(self, providers: Sequence[OcrProvider]) -> None:
        self._providers = tuple(providers)

    def status(self) -> OcrEngineStatus:
        reasons: list[str] = []
        for p in self._providers:
            st = p.status()
            if st.available:
                return st
            reasons.append(f"{st.provider_name}={st.reason}")
        return OcrEngineStatus(
            available=False,
            provider_name="unavailable",
            reason="; ".join(reasons) or "NO_OCR_PROVIDER_CONFIGURED",
        )

    def recognize_image(self, image_bytes: bytes) -> OcrRawResult:
        reasons: list[str] = []
        for p in self._providers:
            st = p.status()
            if not st.available:
                reasons.append(f"{st.provider_name}={st.reason}")
                continue
            res = p.recognize_image(image_bytes)
            if res.ocr_available:
                return res
            reasons.append(f"{res.provider_name}={res.provider_reason}")
        return OcrRawResult(
            ocr_available=False,
            provider_name="unavailable",
            provider_reason="; ".join(reasons) or "NO_OCR_PROVIDER_AVAILABLE",
        )


def create_ocr_provider(mode: str | None = None) -> OcrProvider:
    """Create local OCR provider from explicit mode or `YANYUN_OCR_MODE` env var."""
    eff = (mode or os.environ.get("YANYUN_OCR_MODE") or "auto").strip().lower()
    if eff in {"disabled", "off", "none", "manual"}:
        return DisabledOcrProvider(reason="OCR_DISABLED_BY_CONFIG")
    if eff == "rapidocr":
        return RapidOcrProvider()
    if eff == "windows":
        return WindowsOcrProvider()
    return CompositeOcrProvider((RapidOcrProvider(), WindowsOcrProvider()))
