"""Embedded Liberation Sans fonts distributed with the application under OFL 1.1."""
from functools import lru_cache
from pathlib import Path
from threading import Lock

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

_DIRECTORY = Path(__file__).resolve().parent / 'data' / 'danfse-fonts'
_LOCK = Lock()


@lru_cache(maxsize=1)
def registered_fonts():
    regular = 'DANFSeLiberationSans'
    bold = 'DANFSeLiberationSansBold'
    with _LOCK:
        for name, style in ((regular, 'Regular'), (bold, 'Bold')):
            if name not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(name, str(_DIRECTORY / f'LiberationSans-{style}.ttf')))
    return regular, bold
