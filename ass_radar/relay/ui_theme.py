"""Dark, high-contrast look for the Tkinter radar window.

Only presentation lives here: palette values, radius scale, ttk styles, and the
small flat widgets the GUI is built from.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk
from typing import Any, Callable

from PIL import Image, ImageDraw, ImageTk

BG = "#08070A"
HEADER_BG = "#0B0A0D"
RAIL_BG = "#0D0C10"
PANEL_BG = "#111014"
FIELD_BG = "#151418"
CHIP_BG = "#131216"
FIELD_HOVER = "#221B2A"
BORDER = "#27242E"
BORDER_SOFT = "#1A171F"
TEXT = "#EBE8F0"
TEXT_DIM = "#9E98A9"
TEXT_FAINT = "#6C6676"
ACCENT = "#D946EF"
ACCENT_BRIGHT = "#F2A9FF"
ACCENT_INK = "#1B0424"
SUCCESS = "#4ADE80"
DANGER = "#F43F5E"
DANGER_BRIGHT = "#FDA4AF"
WARNING = "#FBBF24"

# Corner radius scale. Small parts (indicators, small buttons) use the low end,
# fields and buttons the middle, cards and panels the top end. Pills take the
# radius of their own half height.
RADIUS_XS = 6
RADIUS_SM = 10
RADIUS_MD = 14
RADIUS_LG = 20
RADIUS_XL = 24
RADIUS_PILL = 999

FONT_UI = ("Segoe UI", 10)
FONT_UI_SEMI = ("Segoe UI Semibold", 10)
FONT_SECTION = ("Segoe UI Semibold", 8)
FONT_CHIP = ("Segoe UI", 8)
FONT_BRAND = ("Bahnschrift SemiBold", 17)
FONT_BRAND_FALLBACK = ("Segoe UI Semibold", 16)
FONT_SUB = ("Segoe UI Semibold", 8)
FONT_TINY = ("Segoe UI", 9)
FONT_MONO = ("Consolas", 10)

_IMAGE_CACHE: dict[tuple[Any, ...], Any] = {}
_SURFACE_CACHE: dict[tuple[Any, ...], Any] = {}
_SURFACE_CACHE_LIMIT = 400


def blend_hex(start: str, end: str, amount: float) -> str:
    """Return the colour ``amount`` of the way from ``start`` to ``end``."""
    amount = max(0.0, min(1.0, float(amount)))
    start_rgb = _parse_hex(start)
    end_rgb = _parse_hex(end)
    return "#" + "".join(
        f"{round(a + (b - a) * amount):02x}" for a, b in zip(start_rgb, end_rgb)
    )


def _parse_hex(value: str) -> tuple[int, int, int]:
    text = value.lstrip("#")
    return tuple(int(text[index : index + 2], 16) for index in (0, 2, 4))  # type: ignore[return-value]


def _widget_bg(widget: tk.Misc) -> str:
    """Return the colour a child sits on: the surface fill where there is one."""
    fill = getattr(widget, "surface_fill", None)
    if isinstance(fill, str):
        return fill
    try:
        return str(widget.cget("bg"))
    except (tk.TclError, AttributeError):
        return BG


def brand_font(root: tk.Misc) -> tuple[str, int]:
    """Return the brand font, or a close fallback when the face is missing."""
    available = set(tkfont.families(root))
    if FONT_BRAND[0] in available:
        return FONT_BRAND
    return FONT_BRAND_FALLBACK


def rounded_photo(
    master: tk.Misc,
    width: int,
    height: int,
    radius: int,
    fill: str,
    border: str,
    outer: str,
) -> ImageTk.PhotoImage:
    """Return a cached antialiased rounded rectangle with transparent corners."""
    width = max(2, int(width))
    height = max(2, int(height))
    key = ("rounded", str(master), width, height, int(radius), fill, border, outer)
    photo = _SURFACE_CACHE.get(key)
    if photo is not None:
        return photo
    scale = 4 if width <= 640 else 2
    image = Image.new("RGBA", (width * scale, height * scale), (0, 0, 0, 0))
    corner = min(int(radius), (min(width, height) - 1) // 2)
    ImageDraw.Draw(image).rounded_rectangle(
        (0, 0, width * scale - 1, height * scale - 1),
        radius=max(0, corner) * scale,
        fill=fill,
        outline=border,
        width=scale,
    )
    photo = ImageTk.PhotoImage(
        image.resize((width, height), Image.LANCZOS), master=master
    )
    if len(_SURFACE_CACHE) > _SURFACE_CACHE_LIMIT:
        _SURFACE_CACHE.clear()
    _SURFACE_CACHE[key] = photo
    return photo


class RoundedFrame(tk.Frame):
    """Frame that paints a rounded, bordered surface behind its children.

    It is a normal frame, so code can pack or grid children into it as before.
    ``bg`` and ``highlightbackground`` are mapped onto the surface fill and
    border, so existing colour updates keep working.
    """

    def __init__(
        self,
        master: tk.Misc,
        *,
        fill: str = PANEL_BG,
        border: str = BORDER,
        radius: int = RADIUS_LG,
        outer_bg: str | None = None,
        **kwargs: Any,
    ) -> None:
        outer = outer_bg or _widget_bg(master)
        kwargs.pop("bg", None)
        kwargs.pop("highlightthickness", None)
        kwargs.pop("highlightbackground", None)
        super().__init__(master, bg=outer, bd=0, highlightthickness=0, **kwargs)
        self._fill = fill
        self._border = border
        self._radius = int(radius)
        self._outer = outer
        self._photo: ImageTk.PhotoImage | None = None
        self._backdrop = tk.Label(self, bg=outer, bd=0, highlightthickness=0)
        self._backdrop.place(x=0, y=0, relwidth=1, relheight=1)
        self._backdrop.lower()
        self.bind("<Configure>", self._on_surface_configure)

    @property
    def surface_fill(self) -> str:
        """Colour painted inside the rounded border."""
        return self._fill

    def _on_surface_configure(self, event: tk.Event[Any]) -> None:
        if event.widget is not self:
            return
        self._draw_surface(event.width, event.height)

    def _draw_surface(self, width: int | None = None, height: int | None = None) -> None:
        w = int(width if width is not None else self.winfo_width())
        h = int(height if height is not None else self.winfo_height())
        if w < 3 or h < 3:
            return
        self._photo = rounded_photo(
            self, w, h, self._radius, self._fill, self._border, self._outer
        )
        self._backdrop.configure(image=self._photo)

    def configure(self, cnf: Any = None, **kwargs: Any) -> Any:
        if isinstance(cnf, dict):
            kwargs = {**cnf, **kwargs}
            cnf = None
        changed = False
        for key in ("bg", "fill"):
            if key in kwargs:
                self._fill = kwargs.pop(key)
                changed = True
        for key in ("highlightbackground", "highlightcolor", "border"):
            if key in kwargs:
                self._border = kwargs.pop(key)
                changed = True
        if "highlightthickness" in kwargs:
            kwargs.pop("highlightthickness")
        if "radius" in kwargs:
            self._radius = int(kwargs.pop("radius"))
            changed = True
        result = super().configure(cnf) if cnf is not None else super().configure(**kwargs)
        if changed:
            self._draw_surface()
        return result

    config = configure


class RoundedField(RoundedFrame):
    """Rounded shell for an input widget. Pack the widget into ``body``."""

    def __init__(
        self,
        master: tk.Misc,
        *,
        fill: str = FIELD_BG,
        border: str = BORDER,
        radius: int = RADIUS_MD,
        pad: int = 5,
        outer_bg: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            master, fill=fill, border=border, radius=radius, outer_bg=outer_bg, **kwargs
        )
        self.body = tk.Frame(self, bg=fill, bd=0, highlightthickness=0)
        self.body.pack(fill=tk.BOTH, expand=True, padx=pad, pady=pad)


class ChipButton(tk.Canvas):
    """Pill-shaped toggle chip that reads and writes a boolean variable."""

    def __init__(
        self,
        master: tk.Misc,
        *,
        text: str,
        variable: tk.BooleanVar,
        command: Callable[[], None] | None = None,
        fill: str = CHIP_BG,
        active_fill: str = ACCENT,
        border: str = BORDER,
        active_border: str = ACCENT,
        fg: str = TEXT_DIM,
        active_fg: str = ACCENT_INK,
        hover_fill: str = FIELD_HOVER,
        font: tuple[str, int] | tuple[str, int, str] = FONT_CHIP,
        padx: int = 9,
        pady: int = 3,
        radius: int = RADIUS_PILL,
    ) -> None:
        self._outer = _widget_bg(master)
        self._font = tkfont.Font(root=master, font=font)
        self._text = text
        self._variable = variable
        self._command = command
        self._fill = fill
        self._active_fill = active_fill
        self._border = border
        self._active_border = active_border
        self._fg = fg
        self._active_fg = active_fg
        self._hover_fill = hover_fill
        self._radius = int(radius)
        self._hover = False
        self._photo: ImageTk.PhotoImage | None = None
        width = self._font.measure(text) + padx * 2
        height = self._font.metrics("linespace") + pady * 2
        super().__init__(
            master,
            width=width,
            height=height,
            bg=self._outer,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._trace_name = variable.trace_add("write", self._on_variable_change)
        self.bind("<Configure>", self._on_configure)
        self.bind("<Button-1>", self._on_click)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Destroy>", self._on_destroy)
        self._draw()

    def _selected(self) -> bool:
        try:
            return bool(self._variable.get())
        except (tk.TclError, ValueError):
            return False

    def _on_configure(self, event: tk.Event[Any]) -> None:
        if event.widget is not self:
            return
        self._draw()

    def _on_variable_change(self, *_args: Any) -> None:
        if self.winfo_exists():
            self._draw()

    def _on_enter(self, _event: tk.Event[Any]) -> None:
        self._hover = True
        self._draw()

    def _on_leave(self, _event: tk.Event[Any]) -> None:
        self._hover = False
        self._draw()

    def _on_click(self, _event: tk.Event[Any]) -> None:
        self._variable.set(not self._selected())
        if self._command is not None:
            self._command()

    def _on_destroy(self, event: tk.Event[Any]) -> None:
        if event.widget is not self:
            return
        try:
            self._variable.trace_remove("write", self._trace_name)
        except (tk.TclError, ValueError):
            pass

    def _draw(self) -> None:
        width = max(self.winfo_width(), 2)
        height = max(self.winfo_height(), 2)
        if width < 3 or height < 3:
            return
        selected = self._selected()
        fill = self._active_fill if selected else self._fill
        if not selected and self._hover:
            fill = self._hover_fill
        border = self._active_border if selected else self._border
        fg = self._active_fg if selected else self._fg
        self.delete("all")
        self._photo = rounded_photo(
            self, width, height, self._radius, fill, border, self._outer
        )
        self.create_image(0, 0, image=self._photo, anchor=tk.NW)
        self.create_text(
            width / 2,
            height / 2,
            text=self._text,
            fill=fg,
            font=self._font,
            anchor=tk.CENTER,
        )


class HoverButton(tk.Canvas):
    """Rounded flat button that fades its fill on hover."""

    _STEPS = 5
    _STEP_MS = 16

    def __init__(
        self,
        master: tk.Misc,
        *,
        text: str,
        command: Callable[[], None],
        bg: str = FIELD_BG,
        fg: str = TEXT,
        border: str = BORDER,
        hover_bg: str = "#1D2637",
        hover_fg: str | None = None,
        font: tuple[str, int] | tuple[str, int, str] = FONT_UI_SEMI,
        padx: int = 12,
        pady: int = 8,
        anchor: str = "center",
        radius: int = RADIUS_MD,
        **kwargs: Any,
    ) -> None:
        self._outer = _widget_bg(master)
        self._font = tkfont.Font(root=master, font=font)
        self._text = text
        self._command = command
        self._padx = int(padx)
        self._pady = int(pady)
        self._anchor = anchor
        self._radius = int(radius)
        self._bg = bg
        self._fg = fg
        self._border = border
        self._hover_bg = hover_bg
        self._hover_fg = hover_fg or fg
        self._fill = bg
        self._text_color = fg
        self._pressed = False
        self._fade_job: str | None = None
        self._photo: ImageTk.PhotoImage | None = None
        kwargs.pop("bg", None)
        kwargs.pop("fg", None)
        super().__init__(
            master,
            width=self._font.measure(text) + self._padx * 2 + 2,
            height=self._font.metrics("linespace") + self._pady * 2,
            bg=self._outer,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
            **kwargs,
        )
        self.bind("<Configure>", self._on_configure)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self._draw()

    def _on_configure(self, event: tk.Event[Any]) -> None:
        if event.widget is not self:
            return
        self._draw()

    def _draw(self) -> None:
        width = max(self.winfo_width(), 2)
        height = max(self.winfo_height(), 2)
        if width < 3 or height < 3:
            return
        self.delete("all")
        self._photo = rounded_photo(
            self, width, height, self._radius, self._fill, self._border, self._outer
        )
        self.create_image(0, 0, image=self._photo, anchor=tk.NW)
        if self._anchor == "w":
            x, anchor = self._padx, tk.W
        else:
            x, anchor = width / 2, tk.CENTER
        self.create_text(
            x,
            height / 2,
            text=self._text,
            fill=self._text_color,
            font=self._font,
            anchor=anchor,
        )

    def set_palette(
        self, *, bg: str, fg: str, border: str, hover_bg: str, hover_fg: str | None = None
    ) -> None:
        """Replace the resting colours of the button."""
        self._bg = bg
        self._fg = fg
        self._border = border
        self._hover_bg = hover_bg
        self._hover_fg = hover_fg or fg
        self._fill = bg
        self._text_color = fg
        self._draw()

    def configure(self, cnf: Any = None, **kwargs: Any) -> Any:
        if isinstance(cnf, dict):
            kwargs = {**cnf, **kwargs}
            cnf = None
        text = kwargs.pop("text", None)
        if isinstance(text, str):
            self._text = text
            self._draw()
        for key in ("bg", "fg", "border", "radius"):
            if key in kwargs:
                value = kwargs.pop(key)
                if key == "radius":
                    self._radius = int(value)
                elif key == "bg":
                    self._bg = self._fill = value
                elif key == "fg":
                    self._fg = self._text_color = value
                else:
                    self._border = value
                self._draw()
        return super().configure(cnf) if cnf is not None else super().configure(**kwargs)

    config = configure

    def _is_disabled(self) -> bool:
        """Return True when the widget state is disabled."""
        return str(self.cget("state")) == tk.DISABLED

    def _on_enter(self, _event: tk.Event[Any]) -> None:
        if self._is_disabled():
            return
        self._fade_to(self._hover_bg, self._hover_fg)

    def _on_leave(self, _event: tk.Event[Any]) -> None:
        self._fade_to(self._bg, self._fg)

    def _on_press(self, _event: tk.Event[Any]) -> None:
        if self._is_disabled():
            return
        self._pressed = True

    def _on_release(self, event: tk.Event[Any]) -> None:
        if not self._pressed:
            return
        self._pressed = False
        if self._is_disabled():
            return
        inside = (
            0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height()
        )
        if inside and self._command is not None:
            self._command()

    def _fade_to(self, target_bg: str, target_fg: str) -> None:
        if self._fade_job is not None:
            try:
                self.after_cancel(self._fade_job)
            except tk.TclError:
                pass
            self._fade_job = None
        start_bg = self._fill
        start_fg = self._text_color
        self._animate(1, target_bg, target_fg, start_bg, start_fg)

    def _animate(
        self, step: int, target_bg: str, target_fg: str, start_bg: str, start_fg: str
    ) -> None:
        if step > self._STEPS:
            self._fade_job = None
            return
        amount = step / self._STEPS
        self._fill = blend_hex(start_bg, target_bg, amount)
        self._text_color = blend_hex(start_fg, target_fg, amount)
        self._draw()
        self._fade_job = self.after(
            self._STEP_MS, self._animate, step + 1, target_bg, target_fg, start_bg, start_fg
        )


def apply_theme(root: tk.Misc) -> ttk.Style:
    """Install the ttk styles used by the scale and the resource dropdown."""
    style = ttk.Style(root)
    if "clam" in style.theme_names():
        style.theme_use("clam")

    style.configure(
        ".",
        background=RAIL_BG,
        foreground=TEXT,
        font=FONT_UI,
        bordercolor=BORDER,
        focuscolor=RAIL_BG,
        troughcolor=BORDER_SOFT,
    )

    # The rounded shell draws the field border, so the combobox itself is flat.
    style.configure(
        "Dark.TCombobox",
        fieldbackground=FIELD_BG,
        background=FIELD_BG,
        foreground=TEXT,
        bordercolor=FIELD_BG,
        lightcolor=FIELD_BG,
        darkcolor=FIELD_BG,
        arrowcolor=TEXT_DIM,
        arrowsize=14,
        padding=(10, 7, 6, 7),
        relief="flat",
    )
    style.map(
        "Dark.TCombobox",
        fieldbackground=[("readonly", FIELD_BG), ("disabled", RAIL_BG)],
        foreground=[("readonly", TEXT)],
        background=[("active", FIELD_HOVER)],
        bordercolor=[("focus", FIELD_BG), ("active", FIELD_BG)],
        lightcolor=[("focus", FIELD_BG)],
        darkcolor=[("focus", FIELD_BG)],
        arrowcolor=[("active", ACCENT)],
    )

    style.configure(
        "Radar.TNotebook",
        background=BG,
        borderwidth=0,
        lightcolor=BG,
        darkcolor=BG,
        bordercolor=BG,
        tabmargins=(14, 0, 0, 0),
    )
    style.configure(
        "Radar.TNotebook.Tab",
        background=HEADER_BG,
        foreground=TEXT_FAINT,
        padding=(22, 10),
        borderwidth=0,
        lightcolor=HEADER_BG,
        darkcolor=HEADER_BG,
        bordercolor=HEADER_BG,
        font=FONT_UI_SEMI,
    )
    style.map(
        "Radar.TNotebook.Tab",
        background=[("selected", PANEL_BG), ("active", FIELD_HOVER)],
        foreground=[("selected", ACCENT_BRIGHT), ("active", TEXT)],
        lightcolor=[("selected", PANEL_BG), ("active", FIELD_HOVER)],
        darkcolor=[("selected", PANEL_BG), ("active", FIELD_HOVER)],
        bordercolor=[("selected", PANEL_BG)],
        focuscolor=[("selected", PANEL_BG), ("active", FIELD_HOVER)],
    )

    style.configure(
        "Overview.Treeview",
        background=PANEL_BG,
        fieldbackground=PANEL_BG,
        foreground=TEXT,
        bordercolor=BORDER_SOFT,
        lightcolor=PANEL_BG,
        darkcolor=PANEL_BG,
        borderwidth=0,
        rowheight=28,
        font=FONT_UI,
    )
    style.layout("Overview.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
    style.configure(
        "Overview.Treeview.Heading",
        background=RAIL_BG,
        foreground=TEXT_FAINT,
        bordercolor=BORDER_SOFT,
        lightcolor=RAIL_BG,
        darkcolor=RAIL_BG,
        borderwidth=0,
        padding=(8, 7),
        font=FONT_SECTION,
    )
    style.map(
        "Overview.Treeview",
        background=[("selected", FIELD_HOVER)],
        foreground=[("selected", ACCENT_BRIGHT)],
    )
    style.map("Overview.Treeview.Heading", background=[("active", RAIL_BG)])

    style.configure(
        "Dark.Vertical.TScrollbar",
        background=FIELD_BG,
        troughcolor=BG,
        bordercolor=BG,
        lightcolor=BG,
        darkcolor=BG,
        arrowcolor=TEXT_FAINT,
        relief="flat",
        borderwidth=0,
        arrowsize=0,
    )
    style.layout(
        "Dark.Vertical.TScrollbar",
        [
            (
                "Vertical.Scrollbar.trough",
                {
                    "sticky": "ns",
                    "children": [("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})],
                },
            )
        ],
    )
    style.map("Dark.Vertical.TScrollbar", background=[("active", BORDER)])

    listbox_bg = FIELD_BG
    root.option_add("*TCombobox*Listbox.background", listbox_bg)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
    root.option_add("*TCombobox*Listbox.selectForeground", ACCENT_INK)
    root.option_add("*TCombobox*Listbox.borderWidth", 0)
    # The family needs braces: an unbraced "Segoe UI 9" is read as a three part
    # font list and Tk rejects it, which stops the dropdown from opening.
    listbox_font = "{{{family}}} {size}".format(family=FONT_UI[0], size=FONT_UI[1])
    root.option_add("*TCombobox*Listbox.font", listbox_font)
    return style


def checkbox_icons(
    master: tk.Misc,
    *,
    size: int = 14,
    checked: bool = True,
    fill: str = FIELD_BG,
    border: str = BORDER,
    mark: str = ACCENT_INK,
    radius: int = RADIUS_XS,
    gap: int = 7,
) -> tuple[Any, Any]:
    """Return ``(unchecked, checked)`` rounded indicator images with a text gap."""
    key = ("icons", str(master), size, checked, fill, border, mark, radius, gap)
    if key in _IMAGE_CACHE:
        return _IMAGE_CACHE[key]
    supersample = 4
    pad = 2
    side = (size + pad * 2 + gap) * supersample
    box = (
        pad * supersample,
        pad * supersample,
        (pad + size) * supersample - 1,
        (pad + size) * supersample - 1,
    )
    off = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    ImageDraw.Draw(off).rounded_rectangle(
        box, radius=radius * supersample, fill=fill, outline=border, width=supersample
    )
    on = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    marker = ImageDraw.Draw(on)
    marker.rounded_rectangle(
        box, radius=radius * supersample, fill=ACCENT, outline=ACCENT, width=supersample
    )
    if checked:
        stroke = max(int(size * 0.16 * supersample), supersample)
        left, top = box[0], box[1]
        marker.line(
            [
                (left + size * 0.26 * supersample, top + size * 0.52 * supersample),
                (left + size * 0.44 * supersample, top + size * 0.71 * supersample),
            ],
            fill=mark,
            width=stroke,
        )
        marker.line(
            [
                (left + size * 0.44 * supersample, top + size * 0.71 * supersample),
                (left + size * 0.75 * supersample, top + size * 0.28 * supersample),
            ],
            fill=mark,
            width=stroke,
        )
    framed = (size + pad * 2 + gap, size + pad * 2)
    off_photo = ImageTk.PhotoImage(off.resize(framed, Image.LANCZOS), master=master)
    on_photo = ImageTk.PhotoImage(on.resize(framed, Image.LANCZOS), master=master)
    _IMAGE_CACHE[key] = (off_photo, on_photo)
    return _IMAGE_CACHE[key]


class ValueSlider(tk.Canvas):
    """Thin accent slider that reads and writes a float variable."""

    def __init__(
        self,
        master: tk.Misc,
        *,
        variable: tk.DoubleVar,
        minimum: float,
        maximum: float,
        command: Callable[[], None] | None = None,
        height: int = 22,
        width: int = 160,
    ) -> None:
        background = str(master.cget("bg"))
        super().__init__(
            master,
            height=height,
            width=width,
            bg=background,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._background = background
        self._variable = variable
        self._minimum = minimum
        self._maximum = maximum
        self._command = command
        self._hover = False
        self._trace_name = variable.trace_add("write", self._on_variable_change)
        self.bind("<Configure>", lambda _event: self._redraw())
        self.bind("<Button-1>", self._on_pointer)
        self.bind("<B1-Motion>", self._on_pointer)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Destroy>", self._on_destroy)

    def _on_destroy(self, event: tk.Event[Any]) -> None:
        if event.widget is not self:
            return
        try:
            self._variable.trace_remove("write", self._trace_name)
        except (tk.TclError, ValueError):
            pass

    def _on_variable_change(self, *_args: Any) -> None:
        if self.winfo_exists():
            self._redraw()

    def _on_enter(self, _event: tk.Event[Any]) -> None:
        self._hover = True
        self._redraw()

    def _on_leave(self, _event: tk.Event[Any]) -> None:
        self._hover = False
        self._redraw()

    def _on_pointer(self, event: tk.Event[Any]) -> None:
        left, right = self._track_bounds()
        span = max(right - left, 1)
        fraction = max(0.0, min(1.0, (float(event.x) - left) / span))
        self._variable.set(self._minimum + fraction * (self._maximum - self._minimum))
        if self._command is not None:
            self._command()

    def _track_bounds(self) -> tuple[float, float]:
        return 8.0, float(max(self.winfo_width(), 16) - 8)

    def _fraction(self) -> float:
        span = self._maximum - self._minimum
        if span <= 0:
            return 0.0
        try:
            value = float(self._variable.get())
        except (tk.TclError, ValueError):
            return 0.0
        return max(0.0, min(1.0, (value - self._minimum) / span))

    def _redraw(self) -> None:
        self.delete("all")
        width = max(self.winfo_width(), 16)
        height = max(self.winfo_height(), 8)
        middle = height / 2.0
        left, right = self._track_bounds()
        knob_x = left + (right - left) * self._fraction()

        track = "#272430"
        self.create_line(
            left, middle, right, middle, fill=track, width=4, capstyle=tk.ROUND
        )
        if knob_x > left:
            self.create_line(
                left, middle, knob_x, middle, fill=ACCENT, width=4, capstyle=tk.ROUND
            )

        thumb = ACCENT_BRIGHT if self._hover else ACCENT
        self.create_oval(knob_x - 7, middle - 7, knob_x + 7, middle + 7, fill="#20092B", outline="")
        self.create_oval(knob_x - 5, middle - 5, knob_x + 5, middle + 5, fill=thumb, outline="")
        self.create_oval(
            knob_x - 2, middle - 2, knob_x + 2, middle + 2, fill=self._background, outline=""
        )


class RoundedTabs(tk.Frame):
    """Tab strip with rounded tab buttons and one visible page."""

    def __init__(self, master: tk.Misc, *, bg: str = BG) -> None:
        super().__init__(master, bg=bg, bd=0, highlightthickness=0)
        self._bg = bg
        self._bar = tk.Frame(self, bg=bg)
        self._bar.pack(side=tk.TOP, fill=tk.X, padx=14, pady=(10, 0))
        self._content = tk.Frame(self, bg=bg)
        self._content.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self._pages: list[tuple[tk.Frame, HoverButton]] = []
        self._current: tk.Frame | None = None

    def add(self, text: str) -> tk.Frame:
        """Add a page and return it, ready for content."""
        page = tk.Frame(self._content, bg=self._bg)
        button = HoverButton(
            self._bar,
            text=text,
            command=lambda page=page: self.select(page),
            bg=self._bg,
            fg=TEXT_FAINT,
            border=self._bg,
            hover_bg=FIELD_HOVER,
            hover_fg=TEXT,
            font=FONT_UI_SEMI,
            padx=18,
            pady=8,
        )
        button.pack(side=tk.LEFT, padx=(0, 6))
        self._pages.append((page, button))
        if self._current is None:
            self.select(page)
        return page

    def select(self, page: tk.Frame) -> None:
        """Show one page and mark its tab."""
        for child, _button in self._pages:
            if child is not page:
                child.pack_forget()
        page.pack(fill=tk.BOTH, expand=True)
        self._current = page
        for child, button in self._pages:
            if child is page:
                button.set_palette(
                    bg=PANEL_BG,
                    fg=ACCENT_BRIGHT,
                    border=PANEL_BG,
                    hover_bg=PANEL_BG,
                    hover_fg=ACCENT_BRIGHT,
                )
            else:
                button.set_palette(
                    bg=self._bg,
                    fg=TEXT_FAINT,
                    border=self._bg,
                    hover_bg=FIELD_HOVER,
                    hover_fg=TEXT,
                )


class AutoMoveButton(HoverButton):
    """Primary action button that turns into a stop button while movement runs."""

    def __init__(self, master: tk.Misc, *, text: str, command: Callable[[], None]) -> None:
        super().__init__(
            master,
            text=text,
            command=command,
            bg=ACCENT,
            fg=ACCENT_INK,
            border=ACCENT,
            hover_bg=ACCENT_BRIGHT,
            hover_fg=ACCENT_INK,
            font=("Segoe UI Semibold", 11),
            padx=12,
            pady=9,
        )

    def configure(self, cnf: Any = None, **kwargs: Any) -> Any:
        if isinstance(cnf, dict):
            kwargs = {**cnf, **kwargs}
            cnf = None
        result = super().configure(cnf) if cnf is not None else super().configure(**kwargs)
        text = kwargs.get("text")
        if isinstance(text, str):
            self._sync_mode(text)
        return result

    config = configure

    def _sync_mode(self, text: str) -> None:
        running = "stop" in text.lower()
        if running:
            self.set_palette(
                bg=DANGER,
                fg="#FFFFFF",
                border=DANGER_BRIGHT,
                hover_bg=DANGER_BRIGHT,
                hover_fg="#2A0510",
            )
        else:
            self.set_palette(
                bg=ACCENT,
                fg=ACCENT_INK,
                border=ACCENT,
                hover_bg=ACCENT_BRIGHT,
                hover_fg=ACCENT_INK,
            )
