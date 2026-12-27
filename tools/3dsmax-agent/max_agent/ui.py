"""The chat panel docked inside 3ds Max."""
import base64
import glob
import html
import json
import os
import queue
import sys
import threading

try:
    from PySide6 import QtCore, QtGui, QtWidgets  # 3ds Max 2025+
except ImportError:
    from PySide2 import QtCore, QtGui, QtWidgets  # 3ds Max 2021-2024

import pymxs
import qtmax

from . import api, link, max_tools
from .agent import Agent

rt = pymxs.runtime
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "MaxAgent", "config.json")

WELCOME = """سلام! دو راه برای کار با من هست:
۱) بدون کلید API: دکمهٔ «اتصال به Claude Desktop» را بزنید و پرامپت را در برنامهٔ Claude بنویسید. این پنجره باید باز بماند.
۲) با کلید API: پرامپت را همین پایین بنویسید.

برای نتیجهٔ حرفه‌ای عکس نمونه، ابعاد، جنس و سبک را بدهید. مثلاً:
• یک صندلی ناهارخوری مدرن، عرض ۴۸، عمق ۵۲، ارتفاع ۷۸ سانت، بدنهٔ بلوط، نشیمن پارچه‌ای؛ آمادهٔ فروش در 3dsky

ساخت یک مدل فروشی چند مرحله و چند رندر دارد و زمان می‌برد. تکسچرهای باکیفیت خودتان را در پوشهٔ Textures بگذارید. قبل از کار روی صحنهٔ مهم Ctrl+S بزنید."""

STYLES = {"user": ("شما", "#7db8ff"), "agent": ("ایجنت", "#9fe0a0"),
          "step": ("", "#a0a0a0"), "error": ("خطا", "#ff9c8a")}


def load_config():
    try:
        with open(CONFIG, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config(config):
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    with open(CONFIG, "w", encoding="utf-8") as f:
        json.dump(config, f)


def max_python():
    """The python.exe that ships with 3ds Max (sys.executable is 3dsmax.exe here)."""
    root = str(rt.getDir(rt.Name("maxroot")))
    candidates = [os.path.join(sys.prefix, "python.exe")] + sorted(glob.glob(os.path.join(root, "Python*", "python.exe")))
    return next((c for c in candidates if os.path.isfile(c)), None)


def startup_file():
    return os.path.join(str(rt.getDir(rt.Name("userStartupScripts"))), "MaxAgentStartup.ms")


class PromptBox(QtWidgets.QPlainTextEdit):
    submitted = QtCore.Signal()

    # Otherwise 3ds Max treats typed letters as its own keyboard shortcuts.
    def focusInEvent(self, event):
        rt.enableAccelerators = False
        super(PromptBox, self).focusInEvent(event)

    def focusOutEvent(self, event):
        rt.enableAccelerators = True
        super(PromptBox, self).focusOutEvent(event)

    def keyPressEvent(self, event):
        enter = event.key() in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter)
        if enter and not event.modifiers() & QtCore.Qt.ShiftModifier:
            self.submitted.emit()
        else:
            super(PromptBox, self).keyPressEvent(event)


class Panel(QtWidgets.QDockWidget):
    def __init__(self, parent):
        super(Panel, self).__init__("AI Agent", parent)
        self.setObjectName("MaxAgentPanel")
        self.config = load_config()
        self.agent = Agent(max_tools.run, self.show_message)
        self.replies = queue.Queue()
        self.turn = 0  # bumped on stop, so a late reply is recognised and dropped
        self.busy = False
        self.photo = None
        self.in_tool = False  # a render pumps the event loop, so timers can fire in the middle of a tool

        body = QtWidgets.QWidget()
        body.setLayoutDirection(QtCore.Qt.RightToLeft)
        layout = QtWidgets.QVBoxLayout(body)
        self.setWidget(body)

        self.model = QtWidgets.QComboBox()
        for model_id, spec in api.MODELS.items():
            self.model.addItem(spec[0], model_id)
        self.model.setCurrentIndex(max(0, self.model.findData(self.config.get("model"))))
        self.model.currentIndexChanged.connect(self.change_model)
        self.key_button = QtWidgets.QPushButton("کلید API", clicked=lambda: self.ask_key())
        self.new_button = QtWidgets.QPushButton("گفتگوی جدید", clicked=lambda: self.new_chat())
        layout.addLayout(self.row(self.model, self.key_button, self.new_button))

        self.connect_button = QtWidgets.QPushButton(
            "اتصال به Claude Desktop", clicked=lambda: self.connect_claude())
        self.folder_button = QtWidgets.QPushButton("پوشهٔ خروجی و تکسچرها", clicked=lambda: self.open_folder())
        self.test_button = QtWidgets.QPushButton("تست سلامت", clicked=lambda: self.self_test())
        layout.addWidget(self.connect_button)
        layout.addLayout(self.row(self.folder_button, self.test_button))

        if max_tools.max_year() - 3 <= max_tools.NEWEST_ACCEPTED:
            self.lower_button = QtWidgets.QPushButton("کاهش نسخهٔ بستهٔ فروش برای 3dsky", clicked=lambda: self.lower_version())
            layout.addWidget(self.lower_button)

        self.log = QtWidgets.QTextBrowser()
        layout.addWidget(self.log, 1)

        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        self.prompt = PromptBox()
        self.prompt.setPlaceholderText("\u200fچه بسازم؟ (Enter ارسال، Shift+Enter خط جدید)")
        self.prompt.setFixedHeight(80)
        self.prompt.submitted.connect(self.submit)
        layout.addWidget(self.prompt)

        self.photo_button = QtWidgets.QPushButton("افزودن عکس نمونه", clicked=lambda: self.pick_photo())
        self.send_button = QtWidgets.QPushButton("بساز", clicked=lambda: self.stop() if self.busy else self.submit())
        layout.addLayout(self.row(self.photo_button, self.send_button))

        self.autostart = QtWidgets.QCheckBox("با باز شدن \u200e3ds Max\u200f خودکار باز شود")
        self.autostart.setChecked(os.path.exists(startup_file()))
        self.autostart.toggled.connect(self.set_autostart)
        layout.addWidget(self.autostart)

        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.change_model()
        self.set_busy(False)
        self.show_message("agent", WELCOME)

        self.link = None
        try:
            self.link = link.Link()
        except OSError as e:
            self.show_message("error", "اتصال Claude Desktop فعال نشد: %s" % e)
        else:
            self.link_timer = QtCore.QTimer(self)
            self.link_timer.timeout.connect(self.serve_claude)
            self.link_timer.start(100)

    @staticmethod
    def row(*widgets):
        layout = QtWidgets.QHBoxLayout()
        for w in widgets:
            layout.addWidget(w)
        return layout

    # --- display

    def show_message(self, kind, text):
        title, color = STYLES[kind]
        body = html.escape(text).replace("\n", "<br>")
        if title:
            body = '<b style="color:%s">%s:</b><br>%s' % (color, title, body)
        else:
            body = '<span style="color:%s">◂ %s</span>' % (color, body)
        self.log.append('<p dir="rtl">%s</p>' % body)
        self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum())
        self.log.repaint()  # tools block the main thread, so paint the step before it runs

    def set_busy(self, busy):
        self.busy = busy
        self.send_button.setText("توقف" if busy else "بساز")
        self.model.setEnabled(not busy)
        self.new_button.setEnabled(not busy)
        self.photo_button.setEnabled(not busy)
        self.status.setText("%s  |  هزینهٔ تقریبی این گفتگو: %.3f دلار"
                            % ("در حال کار..." if busy else "آماده", self.agent.cost))
        if busy:
            self.timer.start(100)
        else:
            self.timer.stop()

    # --- settings

    def save(self):
        try:
            save_config(self.config)
        except OSError as e:
            self.show_message("error", "تنظیمات ذخیره نشد: %s" % e)

    def change_model(self, *_):
        self.agent.model = self.model.currentData()
        if self.config.get("model") != self.agent.model:
            self.config["model"] = self.agent.model
            self.save()

    def api_key(self):
        return self.config.get("api_key") or os.environ.get("ANTHROPIC_API_KEY")

    def ask_key(self):
        rt.enableAccelerators = False
        try:
            key, ok = QtWidgets.QInputDialog.getText(
                self, "کلید API", "کلیدی را که از platform.claude.com گرفته‌اید اینجا بچسبانید:",
                QtWidgets.QLineEdit.Password)
        finally:
            rt.enableAccelerators = True
        if ok and key.strip():
            self.config["api_key"] = key.strip()
            self.save()
        return bool(self.api_key())

    def set_autostart(self, on):
        try:
            if on:
                launcher = os.path.join(ROOT, "START_AGENT.ms").replace("\\", "/")
                with open(startup_file(), "w", encoding="utf-8-sig") as f:
                    f.write('if doesFileExist @"%s" do fileIn @"%s"\n' % (launcher, launcher))
            elif os.path.exists(startup_file()):
                os.remove(startup_file())
        except OSError as e:
            self.show_message("error", "نشد: %s" % e)

    def open_folder(self):
        try:
            os.makedirs(max_tools.TEXTURES, exist_ok=True)
            os.startfile(max_tools.HOME)
        except OSError as e:
            self.show_message("error", "پوشه باز نشد: %s" % e)

    def lower_version(self):
        if self.busy or self.in_tool or not rt.checkForSave():
            return
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, "پوشهٔ بستهٔ فروش", max_tools.EXPORTS)
        if not folder:
            return
        self.in_tool = True
        try:
            year = max_tools.lower_version(folder)
        except (max_tools.ToolError, OSError) as e:
            self.show_message("error", "نسخه پایین نیامد: %s" % e)
        else:
            self.show_message("agent", "بسته برای 3ds Max %d ذخیره شد و ZIP به‌روز است. همین حالا مدل باز است؛ قبل از "
                                       "آپلود متریال‌ها و ظاهرش را نگاه کنید." % year)
        finally:
            self.in_tool = False

    def self_test(self):
        if self.busy or self.in_tool:
            return
        self.show_message("step", "تست سلامت؛ تا دو دقیقه طول می‌کشد")
        self.in_tool = True
        try:
            results = max_tools.self_test()
        except max_tools.ToolError:
            self.show_message("error", "تست سلامت به یک صحنهٔ خالی نیاز دارد: File > New > New All.")
            return
        finally:
            self.in_tool = False
        passed = all(ok for _, ok, _ in results)
        report = "\n".join("%s %s  %s" % ("OK  " if ok else "FAIL", step, detail) for step, ok, detail in results)
        self.show_message("agent" if passed else "error",
                          ("همه چیز سالم است.\n" if passed else "بخشی از ابزارها کار نکرد. این متن را کپی کنید و بفرستید:\n") + report)

    # --- Claude Desktop

    def connect_claude(self):
        folders, python = link.claude_folders(), max_python()
        if not folders:
            self.show_message("error", "برنامهٔ Claude Desktop پیدا نشد. از claude.ai/download نصبش کنید، یک بار بازش "
                                       "کنید و وارد حسابتان شوید، بعد دوباره این دکمه را بزنید.")
            return
        if not python:
            self.show_message("error", "فایل python.exe در پوشهٔ 3ds Max پیدا نشد.")
            return
        try:
            for folder in folders:
                link.register(folder, python, os.path.join(ROOT, "claude_bridge.py"))
        except (OSError, ValueError) as e:
            self.show_message("error", "تنظیم Claude Desktop انجام نشد: %s" % e)
            return
        self.show_message("agent", "تنظیم شد. حالا:\n"
                          "۱) Claude Desktop را کامل ببندید (کنار ساعت ویندوز، راست‌کلیک روی آیکونش، Quit) و دوباره باز کنید.\n"
                          "۲) در یک گفتگوی جدید بنویسید: «در 3ds Max یک میز گرد چوبی بساز». اگر ابزار 3ds-max را ندید، "
                          "Claude را ببندید، این دکمه را دوباره بزنید و بعد بازش کنید.\n"
                          "۳) وقتی اجازهٔ استفاده از ابزار خواست، تأیید کنید.\n"
                          "جای پوشهٔ ایجنت را عوض نکنید؛ اگر عوض شد دوباره این دکمه را بزنید.")

    def serve_claude(self):
        # Main thread, like poll(): one queued call per tick keeps 3ds Max responsive.
        if self.in_tool:
            return
        try:
            name, args, answer = self.link.calls.get_nowait()
        except queue.Empty:
            return
        result = ("The panel failed to run this tool.", True)
        self.in_tool = True
        try:
            result = self.agent.call_tool(name, args)
        finally:
            self.in_tool = False
            answer.put(result)

    # --- conversation

    def pick_photo(self):
        if self.photo:
            self.set_photo(None)
            return
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "عکس نمونه", "", "Images (*.png *.jpg *.jpeg *.bmp *.webp)")
        if not path:
            return
        image = QtGui.QImage(path)
        if image.isNull():
            self.show_message("error", "این عکس باز نشد.")
            return
        if max(image.width(), image.height()) > 1568:
            image = image.scaled(1568, 1568, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation)
        buffer = QtCore.QBuffer()
        buffer.open(QtCore.QIODevice.WriteOnly)
        image.save(buffer, "JPG", 88)
        self.set_photo(base64.b64encode(bytes(buffer.data())).decode("ascii"))

    def set_photo(self, data):
        self.photo = data
        self.photo_button.setText("حذف عکس" if data else "افزودن عکس نمونه")

    def new_chat(self):
        if self.in_tool:
            return
        self.agent.reset()
        self.log.clear()
        self.set_busy(False)
        self.show_message("agent", WELCOME)

    def submit(self):
        text = self.prompt.toPlainText().strip()
        if self.busy or self.in_tool or not text:
            return
        if not self.api_key() and not self.ask_key():
            self.show_message("error", "نوشتن پرامپت در این پنجره کلید API می‌خواهد. بدون کلید، دکمهٔ «اتصال به "
                                       "Claude Desktop» را بزنید و پرامپت را در برنامهٔ Claude بنویسید.")
            return
        self.prompt.clear()
        self.show_message("user", text + ("\n[عکس پیوست شد]" if self.photo else ""))
        self.agent.ask(text, self.photo)
        self.set_photo(None)
        self.request()

    def request(self):
        self.set_busy(True)
        turn, key, body = self.turn, self.api_key(), self.agent.request_body()

        def work():
            try:
                self.replies.put((turn, api.send(key, body), None))
            except Exception as e:
                self.replies.put((turn, None, str(e)))

        threading.Thread(target=work, daemon=True).start()

    def poll(self):
        # Runs on the main thread, the only one allowed to touch the 3ds Max scene.
        if self.in_tool:
            return
        try:
            turn, response, error = self.replies.get_nowait()
        except queue.Empty:
            return
        if turn != self.turn:
            return
        self.timer.stop()
        self.in_tool = True
        again = False
        try:
            if error:
                self.show_message("error", error)
            else:
                again = self.agent.handle(response)
        finally:
            self.in_tool = False
            if again and turn == self.turn:  # stop may have been pressed during a render
                self.request()
            elif turn == self.turn:
                self.set_busy(False)

    def stop(self):
        self.turn += 1
        self.set_busy(False)
        self.show_message("step", "متوقف شد. برای ادامه بنویسید «ادامه بده».")


_panel = None


def show():
    global _panel
    if _panel is None:
        main = qtmax.GetQMaxMainWindow()
        _panel = Panel(main)
        main.addDockWidget(QtCore.Qt.RightDockWidgetArea, _panel)
        _panel.setFloating(True)
        _panel.resize(430, 680)
    elif _panel.link:
        _panel.link.announce()  # another 3ds Max may have taken over in the meantime
    _panel.show()
    _panel.raise_()
    return _panel
