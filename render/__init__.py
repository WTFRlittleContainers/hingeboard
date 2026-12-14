"""Hingeboard's graphical layer (docs/render-layer.md): the pass pipeline
(board), the gradient/glow/icon engine, the pattern generators, and the
RenderContext facade.  The app file reaches render through this package;
render reaches the app through nothing but the context it is handed."""
from . import board, context, flow, glow, icons, patterns, quake, support
from . import flair
from .board import render_board
from .context import RenderContext
from .flair import Flair
