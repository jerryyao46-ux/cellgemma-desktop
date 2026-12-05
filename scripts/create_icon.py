"""Render the original SVG app mark into Windows icon sizes."""
from pathlib import Path
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtCore import Qt
from PySide6.QtSvg import QSvgRenderer
from PIL import Image

root = Path(__file__).resolve().parents[1]
app = QGuiApplication.instance() or QGuiApplication([])
svg = QSvgRenderer(str(root / 'web' / 'icon.svg'))
if not svg.isValid(): raise ValueError('Invalid application SVG')
image = QImage(512, 512, QImage.Format_ARGB32)
image.fill(Qt.transparent)
painter = QPainter(image)
painter.setRenderHint(QPainter.Antialiasing)
svg.render(painter)
painter.end()
image.save(str(root / 'web' / 'icon.png'))
with Image.open(root / 'web' / 'icon.png') as icon:
    icon.save(root / 'web' / 'icon.ico', sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])
