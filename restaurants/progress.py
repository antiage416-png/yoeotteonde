"""
터미널 진행 바

    [일반음식점 서대문구] ████████░░░░░░░░  1,750/3,533 (49%) · 경과 1분 12초 · 남은 시간 약 1분 15초

- 같은 줄을 계속 덮어써서(\\r) 실시간으로 갱신
- 재시도 같은 알림은 log()로 남기면 진행 바 위에 한 줄씩 쌓이고, 진행 바는 아래에 다시 그려짐
"""
import shutil
import sys
import time
import unicodedata

BAR_WIDTH = 20


def _width(text):
    """터미널에서 차지하는 칸 수 (한글 등 넓은 글자는 2칸)"""
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in text)


def _fmt_seconds(sec):
    sec = int(sec)
    if sec < 60:
        return f"{sec}초"
    return f"{sec // 60}분 {sec % 60}초"


class Progress:
    def __init__(self, title, total=None, stream=None):
        self.title = title.replace("서울특별시 ", "")  # 한 줄에 들어가도록 짧게
        self.total = total
        self.done = 0
        self.extra = ""
        self.stream = stream or sys.stdout
        self.started = time.monotonic()
        self._line_len = 0
        self._draw()

    def update(self, done, total=None, extra=""):
        self.done = done
        if total is not None:
            self.total = total
        self.extra = extra
        self._draw()

    def log(self, message):
        """진행 바를 지우고 메시지를 한 줄 남긴 뒤, 진행 바를 다시 그림"""
        self._clear()
        self.stream.write(message + "\n")
        self._draw()

    def finish(self, message=None):
        self._draw()
        self.stream.write("\n")
        if message:
            self.stream.write(message + "\n")
        self.stream.flush()

    def _clear(self):
        self.stream.write("\r" + " " * min(self._line_len, shutil.get_terminal_size((100, 20)).columns - 1) + "\r")

    def _draw(self):
        elapsed = time.monotonic() - self.started
        parts = []
        if self.total:
            ratio = min(self.done / self.total, 1)
            filled = int(BAR_WIDTH * ratio)
            bar = "█" * filled + "░" * (BAR_WIDTH - filled)
            head = f"[{self.title}] {bar} {self.done:,}/{self.total:,} ({ratio:.0%})"
            if 0 < self.done < self.total:
                remaining = elapsed / self.done * (self.total - self.done)
                parts.append(f"남은 시간 약 {_fmt_seconds(remaining)}")
        else:
            head = f"[{self.title}] {self.done:,}건"
        parts.append(f"경과 {_fmt_seconds(elapsed)}")
        if self.extra:
            parts.append(self.extra)

        # 터미널 폭을 넘으면 줄이 바뀌어 진행 바가 여러 줄로 쌓이므로, 뒤쪽 정보부터 빼서 한 줄 유지
        max_width = shutil.get_terminal_size((100, 20)).columns - 1
        line = " · ".join([head] + parts)
        while parts and _width(line) > max_width:
            parts.pop()
            line = " · ".join([head] + parts)

        self._clear()
        self.stream.write(line)
        self.stream.flush()
        self._line_len = _width(line)
