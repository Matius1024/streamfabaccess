# StreamFab dostęp — wtyczka globalna NVDA dla instalatora aktualizacji StreamFab (StreamFab_x64_setup.exe).
# Instalator to własne okno Win32 (#32770, „StreamFab Installer”) z uprawnieniami administratora, które samo
# instaluje i zamyka się po ok. minucie. Nie wysyła NVDA żadnych zdarzeń (moduł aplikacji nawet się nie ładuje),
# dlatego wtyczka globalna co sekundę szuka tego okna i czyta je przez Win32.

import ctypes
import ctypes.wintypes as w
import threading
import time

import globalPluginHandler
import queueHandler
import ui
from logHandler import log
from scriptHandler import script

CATEGORY = "StreamFab dostęp"
user32 = ctypes.windll.user32
EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, w.HWND, w.LPARAM)
PBM_GETRANGE, PBM_GETPOS = 0x0407, 0x0408
SMTO_ABORTIFHUNG = 0x0002
SKIP_CLASSES = ("ScrollBar",)
INSTALLER = ("#32770", "StreamFab Installer")


def say(text):
	queueHandler.queueFunction(queueHandler.eventQueue, ui.message, text)


def _text(h):
	buf = ctypes.create_unicode_buffer(1024)
	user32.GetWindowTextW(h, buf, 1024)
	return buf.value.strip()


def _cls(h):
	buf = ctypes.create_unicode_buffer(256)
	user32.GetClassNameW(h, buf, 256)
	return buf.value


def _send(h, msg, wp=0):
	res = ctypes.c_size_t()
	if not user32.SendMessageTimeoutW(h, msg, wp, 0, SMTO_ABORTIFHUNG, 500, ctypes.byref(res)):
		return None
	return res.value


def _enum(fn, parent=None):
	out = []
	cb = EnumProc(lambda h, l: out.append(h) or True)
	if parent:
		user32.EnumChildWindows(parent, cb, 0)
	else:
		user32.EnumWindows(cb, 0)
	return [h for h in out if fn(h)]


def snapshot(pid):
	"""(tytuł, teksty, procent lub None, opis do logu) widocznych okien procesu."""
	def own(h):
		p = w.DWORD()
		user32.GetWindowThreadProcessId(h, ctypes.byref(p))
		return p.value == pid and user32.IsWindowVisible(h)
	title, texts, pct, dump = "", [], None, []
	for top in _enum(own):
		title = title or _text(top)
		dump.append("top %s %r" % (_cls(top), _text(top)))
		for h in _enum(user32.IsWindowVisible, top):
			c, t = _cls(h), _text(h)
			dump.append("  %s %r id=%d" % (c, t, user32.GetDlgCtrlID(h)))
			if c == "msctls_progress32":
				hi, pos = _send(h, PBM_GETRANGE, 0), _send(h, PBM_GETPOS)
				if hi and pos is not None:
					pct = min(100, int(pos * 100 / hi))
			elif t and c not in SKIP_CLASSES and t != title:
				texts.append(t)
	return title, texts, pct, dump


def installerPid():
	h = user32.FindWindowW(*INSTALLER)
	if not h:
		return None
	p = w.DWORD()
	user32.GetWindowThreadProcessId(h, ctypes.byref(p))
	return p.value


class Watcher(threading.Thread):
	"""Co sekundę sprawdza, czy jest okno instalatora; ogłasza jego pojawienie się, nowe napisy, postęp i zamknięcie."""

	def __init__(self):
		super().__init__(name="StreamFabInstallerDostep", daemon=True)
		self.running = True
		self.pid = None

	def run(self):
		while self.running:
			try:
				self.poll()
			except Exception:
				log.warning("StreamFab dostęp (instalator): błąd odczytu okna", exc_info=True)
			time.sleep(1.0)

	def poll(self):
		pid = installerPid()
		if pid != self.pid:
			if self.pid:
				say("Instalator StreamFab zakończył pracę.")
			self.pid, self.lastPct, self.seen = pid, None, set()
			if not pid:
				return
			log.info("StreamFab dostęp: okno instalatora:\n" + "\n".join(snapshot(pid)[3]))
			say("Instalator aktualizacji StreamFab. Trwa instalacja, okno zamknie się samo. Ctrl+Shift+R czyta stan.")
		if not pid:
			return
		title, texts, pct, _ = snapshot(pid)
		new = [t for t in texts if t not in self.seen]
		self.seen.update(texts)
		if new:
			say(". ".join(new))
		if pct is not None and (self.lastPct is None or pct >= self.lastPct + 10 or pct == 100 != self.lastPct):
			self.lastPct = pct
			say("Postęp %d%%" % pct)


def describe(pid):
	title, texts, pct, _ = snapshot(pid)
	parts = [title or "Instalator StreamFab"] + texts
	if pct is not None:
		parts.append("Postęp %d%%" % pct)
	return ". ".join(parts)


class GlobalPlugin(globalPluginHandler.GlobalPlugin):

	def __init__(self):
		super().__init__()
		self.watcher = Watcher()
		self.watcher.start()

	def terminate(self):
		self.watcher.running = False
		super().terminate()

	def getScript(self, gesture):
		# Ctrl+Shift+R przejmujemy tylko wtedy, gdy instalator jest otwarty; inaczej działa skrót modułów StreamFab.
		if not self.watcher.pid:
			return None
		return super().getScript(gesture)

	@script(description="Czyta stan instalatora aktualizacji StreamFab (działa, gdy instalator jest otwarty)",
		category=CATEGORY, gesture="kb:control+shift+r")
	def script_readInstaller(self, gesture):
		pid = self.watcher.pid
		ui.message(describe(pid) if pid else "Okno instalatora StreamFab nie jest otwarte.")
