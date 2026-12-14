"""The render facade (docs/render-layer.md 1.4): everything the pass modules
may see of the app, assembled once per draw by App._render_ctx().  The engine
reads the live Style object through `st`; geometry arrives as the items()
rect list; interaction-display state as plain values; the pane's own chrome
arrives as a callback (`panel_rows`) plus its spec.  The render package
reaches nothing else - no input stack, no word files, no layer shell."""


class RenderContext:
    __slots__ = ("st", "rot", "top_pad", "mode", "panel", "panel_spec", "panel_rows",
                 "items", "touch", "pressed", "latched", "caps", "lrt",
                 "stick_origin", "sticks", "stick", "dpad", "dict_state",
                 "hover", "notouch", "screens_tv", "touchpad_on", "touchpad_abs",
                 "composite_surface", "frame_dims", "letters", "mode_keys",
                 "shifted", "pad_colors", "glow_kinds", "arrow_names",
                 "quake_arrows", "arrow_codes", "capslock_code", "shift_codes",
                 "btn_select_code", "flair")

    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)
