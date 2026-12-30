"""读画面上的中文：用 Windows 自带的文字识别，不装任何东西。

开一个常驻的 PowerShell 进程（Windows 自带），一张图约几十到一两百毫秒。
"""
from __future__ import annotations

import os
import queue
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

import cv2

_PS = r'''
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics,ContentType=WindowsRuntime]
$null=[Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime]
$as=([System.WindowsRuntimeSystemExtensions].GetMethods()|?{$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'})[0]
function W($op,$t){$k=$as.MakeGenericMethod($t).Invoke($null,@($op));$k.Wait()|Out-Null;$k.Result}
$e=[Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage((New-Object Windows.Globalization.Language 'zh-Hans-CN'))
if($e -eq $null){[Console]::Out.WriteLine('NO');exit}
[Console]::Out.WriteLine('OK');[Console]::Out.Flush()
while($null -ne ($p=[Console]::In.ReadLine())){
 try{
  $f=W ([Windows.Storage.StorageFile]::GetFileFromPathAsync($p)) ([Windows.Storage.StorageFile])
  $s=W ($f.OpenReadAsync()) ([Windows.Storage.Streams.IRandomAccessStreamWithContentType])
  $d=W ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($s)) ([Windows.Graphics.Imaging.BitmapDecoder])
  $b=W ($d.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
  $r=W ($e.RecognizeAsync($b)) ([Windows.Media.Ocr.OcrResult])
  foreach($l in $r.Lines){$x0=1e9;$y0=1e9;$x1=0;$y1=0
   foreach($w in $l.Words){$q=$w.BoundingRect;$x0=[Math]::Min($x0,$q.X);$y0=[Math]::Min($y0,$q.Y);$x1=[Math]::Max($x1,$q.X+$q.Width);$y1=[Math]::Max($y1,$q.Y+$q.Height)}
   [Console]::Out.WriteLine("L`t$x0`t$y0`t$x1`t$y1`t"+$l.Text)}
  $b.Dispose();$s.Dispose()
 }catch{[Console]::Out.WriteLine("E`t"+$_.Exception.Message.Replace("`n",' '))}
 [Console]::Out.WriteLine(".`t"+$p);[Console]::Out.Flush()
}
'''


@dataclass
class Text:
    s: str          # 去掉空格的文字
    x: float        # 中心，按整幅画面归一化
    y: float
    x0: float
    x1: float


class Ocr:
    def __init__(self):
        self.dir = Path(tempfile.mkdtemp(prefix="topfun_ocr_"))
        (self.dir / "o.ps1").write_text(_PS, "utf-8-sig")
        self.p = subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(self.dir / "o.ps1")],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=0x08000000)
        self.q: queue.Queue = queue.Queue()
        threading.Thread(target=self._pump, daemon=True).start()
        if self._line(30) != "OK":
            raise RuntimeError("Windows 没有装中文文字识别（设置 → 时间和语言 → 语言 → 中文 → 光学字符识别）")
        self.n = 0

    def _pump(self):
        for b in self.p.stdout:
            self.q.put(b.decode("utf8", "replace").rstrip("\r\n"))
        self.q.put(None)

    def _line(self, limit):
        try:
            return self.q.get(timeout=limit)
        except queue.Empty:
            return None

    def read(self, frame, box=(0, 0, 1, 1), scale=None) -> list[Text]:
        """box：只读画面里的这一块 (x0, y0, x1, y1)，都按 0~1。"""
        h, w = frame.shape[:2]
        x0, y0, x1, y1 = int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h)
        im = frame[y0:y1, x0:x1]
        k = scale or 1440 / h
        if abs(k - 1) > .02:
            im = cv2.resize(im, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
        self.n += 1                                  # 每张图一个新名字：旧图可能还被占着，存不进去就会认成上一张
        f = self.dir / f"{self.n}.png"
        try:
            (self.dir / f"{self.n - 4}.png").unlink(missing_ok=True)
        except OSError:
            pass
        if not cv2.imwrite(str(f), im, [cv2.IMWRITE_PNG_COMPRESSION, 1]):
            return []
        self.p.stdin.write((str(f) + "\n").encode("utf8"))
        self.p.stdin.flush()
        out = []
        while (ln := self._line(10)) is not None:
            if ln.startswith(".\t"):
                if ln[2:] == str(f):
                    break
                out = []                             # 上一张图迟到的回答：不要
                continue
            if ln.startswith("L\t"):
                _, a, b, c, d, s = ln.split("\t", 5)
                a, b, c, d = (float(v) / k for v in (a, b, c, d))
                out.append(Text(s.replace(" ", ""), (x0 + (a + c) / 2) / w, (y0 + (b + d) / 2) / h,
                                (x0 + a) / w, (x0 + c) / w))
        return out

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(3)
        except (OSError, subprocess.TimeoutExpired):
            self.p.kill()
        for f in self.dir.glob("*"):
            try:
                os.unlink(f)
            except OSError:
                pass
        try:
            self.dir.rmdir()
        except OSError:
            pass
