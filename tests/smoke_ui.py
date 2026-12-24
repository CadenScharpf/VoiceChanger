"""Check the actual Qt window and ML worker on Windows without opening a mic."""

import time


def main():
    from voicechanger.ui import QApplication, Main, STYLE

    app = QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    window = Main()
    from PySide6.QtCore import Qt

    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    window.show()
    timeout = time.monotonic() + 90
    while window.pending and time.monotonic() < timeout:
        app.processEvents()
        time.sleep(0.025)
    app.processEvents()
    print(window.status.text(), window.banner.info.text(), flush=True)
    window.grab().save("work/home.png")
    assert window.runtime and not window.live and window.send.isEnabled()
    window.close()
    app.processEvents()


if __name__ == "__main__":
    main()
