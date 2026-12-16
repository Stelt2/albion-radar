"""MARKET tab: filters, a sortable flip table, a cart and the market log.

The tab reads the prices that :mod:`ass_radar.relay.market_feed` stores and
shows Black Market flips. It reuses the window's existing widgets, colours and
fonts, so it looks like the rest of the app.
"""

from __future__ import annotations

import time
import tkinter as tk
from tkinter import ttk
from typing import Any

from ass_radar.mobile_core import MARKET_WATCH
from ass_radar.relay.item_names import (
    item_name,
    quality_label,
    quality_short,
)
from ass_radar.relay.market_feed import (
    MARKET_FEED,
    MarketFlip,
    MarketOffer,
    flips,
    is_buy_order,
    is_city_offer,
    item_key,
    offer_enchantment,
    offer_tier,
    sell_city_name,
)
from ass_radar.relay.ui_theme import (
    ACCENT,
    ACCENT_BRIGHT,
    ACCENT_INK,
    BG,
    BORDER,
    BORDER_SOFT,
    DANGER,
    FIELD_BG,
    FIELD_HOVER,
    FONT_MONO,
    FONT_SECTION,
    FONT_SUB,
    FONT_TINY,
    FONT_UI,
    HoverButton,
    PANEL_BG,
    RADIUS_LG,
    RADIUS_MD,
    RADIUS_SM,
    RoundedField,
    RoundedFrame,
    TEXT,
    TEXT_DIM,
    TEXT_FAINT,
)

MAX_MARKET_ROWS = 300
MARKET_MIN_PROFIT_MIN = -10_000_000
MARKET_MAX_AGE_DEFAULT = 1440
MARKET_MAX_AGE_MAX = 10080
MARKET_WATCH_REDRAW_MS = 500
MARKET_AUTO_REFRESH_MS = 2000
EMPTY_NO_PRICES = "No prices yet: turn Market watch on and open a market in the game."
EMPTY_NO_SELL_OFFERS = (
    "No city sell offers: open a city market and flip a few pages."
)
EMPTY_NO_BUY_ORDERS = (
    "No buy orders: open a city market or the Black Market and flip a few pages."
)
EMPTY_NO_MATCH = (
    "No match: no item has a city sell offer and a buy order in another city "
    "for the same enchantment."
)
EMPTY_OLD = "All prices are older than the max age."
MARKET_CITIES = (
    "Martlock",
    "Bridgewatch",
    "Fort Sterling",
    "Lymhurst",
    "Thetford",
    "Caerleon",
    "Black Market",
)
MARKET_TIER_VALUES = ("All", "4", "5", "6", "7", "8")
MARKET_ENCHANT_VALUES = ("All", "0", "1", "2", "3")
MARKET_QUALITY_VALUES = ("All", "1", "2", "3", "4", "5")
MARKET_HEADINGS = (
    ("item", "Item"),
    ("tier", "Tier"),
    ("ench", "Ench"),
    ("quality", "Qual"),
    ("city", "Buy city"),
    ("buy", "Buy price"),
    ("sell_city", "Sell city"),
    ("sell", "Sell price"),
    ("each", "Profit each"),
    ("total", "Profit total"),
    ("size", "Size"),
    ("age", "Age"),
)
MARKET_SORT_KEYS = {
    "item": lambda flip: item_name(
        flip.city_offer.item_group_type_id, flip.city_offer.item_type_id
    ).lower(),
    "tier": lambda flip: offer_tier(flip.city_offer) or 0,
    "ench": lambda flip: offer_enchantment(flip.city_offer) or 0,
    "quality": lambda flip: flip.city_offer.quality or 0,
    "city": lambda flip: (flip.city_offer.location or "").lower(),
    "buy": lambda flip: flip.city_offer.unit_price_silver,
    "sell_city": lambda flip: (sell_city_name(flip.sell_offer) or "").lower(),
    "sell": lambda flip: flip.sell_offer.unit_price_silver,
    "each": lambda flip: flip.unit_profit_silver,
    "total": lambda flip: flip.total_profit_silver,
    "size": lambda flip: flip.size,
    "age": lambda flip: flip.age_minutes,
}


class MarketTabMixin:
    """Build and run the MARKET tab. Mixed into :class:`RadarGui`."""

    def _init_market_tab_state(self) -> None:
        self._market_tier_var = tk.StringVar(value="All")
        self._market_enchant_var = tk.StringVar(value="All")
        self._market_quality_var = tk.StringVar(value="All")
        self._market_buy_cities = {
            name: tk.BooleanVar(value=True) for name in MARKET_CITIES
        }
        self._market_sell_cities = {
            name: tk.BooleanVar(value=True) for name in MARKET_CITIES
        }
        self._market_setup_fee = tk.BooleanVar(value=False)
        self._market_max_age = tk.IntVar(value=MARKET_MAX_AGE_DEFAULT)
        self._market_auto_refresh = tk.BooleanVar(value=True)
        self._market_sort_column = "total"
        self._market_sort_reverse = True
        self._market_flips: list[MarketFlip] = []
        self._market_row_flips: dict[str, MarketFlip] = {}
        self._market_cart: dict[Any, MarketFlip] = {}
        self._cart_row_keys: dict[str, Any] = {}
        self._market_tree: ttk.Treeview | None = None
        self._market_cart_tree: ttk.Treeview | None = None
        self._market_cart_card: tk.Frame | None = None
        self._market_log_text: tk.Text | None = None
        self._market_log_shown: tuple[str, ...] = ()
        self._market_empty_var = tk.StringVar(value="")
        self._market_empty_label: tk.Label | None = None
        self._market_cart_buy_var = tk.StringVar(value="0")
        self._market_cart_sell_var = tk.StringVar(value="0")
        self._market_cart_profit_var = tk.StringVar(value="0")
        self._market_cart_size_var = tk.StringVar(value="0")
        self._market_auto_after: str | None = None

    def _apply_market_filters(self, data: dict[str, Any]) -> None:
        tier = data.get("market_tier")
        if tier in MARKET_TIER_VALUES:
            self._market_tier_var.set(tier)
        enchant = data.get("market_enchant")
        if enchant in MARKET_ENCHANT_VALUES:
            self._market_enchant_var.set(enchant)
        quality = data.get("market_quality")
        if quality in MARKET_QUALITY_VALUES:
            self._market_quality_var.set(quality)
        old_cities = data.get("market_cities")
        for key, variables in (
            ("market_buy_cities", self._market_buy_cities),
            ("market_sell_cities", self._market_sell_cities),
        ):
            saved = data.get(key)
            if not isinstance(saved, dict) and isinstance(old_cities, dict):
                saved = old_cities
            if isinstance(saved, dict):
                for name, variable in variables.items():
                    value = saved.get(name)
                    if isinstance(value, bool):
                        variable.set(value)
        setup = data.get("market_setup_fee")
        if isinstance(setup, bool):
            self._market_setup_fee.set(setup)
        max_age = data.get("market_max_age")
        if isinstance(max_age, int) and not isinstance(max_age, bool):
            self._market_max_age.set(max(1, min(MARKET_MAX_AGE_MAX, max_age)))
        auto = data.get("market_auto_refresh")
        if isinstance(auto, bool):
            self._market_auto_refresh.set(auto)

    def _market_tab_settings(self) -> dict[str, Any]:
        return {
            "market_tier": self._market_tier_var.get(),
            "market_enchant": self._market_enchant_var.get(),
            "market_quality": self._market_quality_var.get(),
            "market_buy_cities": {
                name: bool(variable.get())
                for name, variable in self._market_buy_cities.items()
            },
            "market_sell_cities": {
                name: bool(variable.get())
                for name, variable in self._market_sell_cities.items()
            },
            "market_setup_fee": bool(self._market_setup_fee.get()),
            "market_max_age": self._market_max_age_value(),
            "market_auto_refresh": bool(self._market_auto_refresh.get()),
        }

    def _build_market_tab(self, parent: tk.Misc) -> None:
        """Build the MARKET tab: filters, table, cart and log."""
        page = tk.Frame(parent, bg=BG)
        page.pack(fill=tk.BOTH, expand=True, padx=22, pady=(16, 18))

        head = tk.Frame(page, bg=BG)
        head.pack(fill=tk.X)
        tk.Label(
            head, text="Market", bg=BG, fg=TEXT, font=("Segoe UI Semibold", 16)
        ).pack(anchor="w")
        tk.Label(
            head,
            text="City-to-city and Black Market flips from the live prices. Find flips, then add them to the cart.",
            bg=BG,
            fg=TEXT_FAINT,
            font=FONT_SUB,
        ).pack(anchor="w", pady=(3, 0))

        scroll_area = tk.Frame(page, bg=BG)
        scroll_area.pack(fill=tk.BOTH, expand=True, pady=(14, 0))
        scrollbar = ttk.Scrollbar(
            scroll_area, orient="vertical", style="Dark.Vertical.TScrollbar"
        )
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        canvas = tk.Canvas(
            scroll_area,
            bg=BG,
            highlightthickness=0,
            bd=0,
            yscrollcommand=scrollbar.set,
        )
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.configure(command=canvas.yview)
        self._market_canvas = canvas
        holder = tk.Frame(canvas, bg=BG)
        self._market_window = canvas.create_window((0, 0), window=holder, anchor="nw")
        holder.bind(
            "<Configure>",
            lambda _event: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.bind(
            "<Configure>",
            lambda event: canvas.itemconfigure(self._market_window, width=event.width),
        )
        inner = tk.Frame(holder, bg=BG)
        inner.pack(fill=tk.BOTH, expand=True, padx=(0, 12), pady=(0, 12))

        self._build_market_filters(inner)
        self._build_market_table(inner)
        self._build_market_cart(inner)
        self._build_market_log(inner)
        self._find_flips()
        self._render_market_log()

    def _build_market_filters(self, parent: tk.Misc) -> None:
        card = RoundedFrame(
            parent, fill=PANEL_BG, border=BORDER_SOFT, radius=RADIUS_LG
        )
        card.pack(fill=tk.X, pady=(0, 10))
        body = tk.Frame(card, bg=PANEL_BG)
        body.pack(fill=tk.X, padx=14, pady=(10, 12))
        row1 = tk.Frame(body, bg=PANEL_BG)
        row1.pack(fill=tk.X)
        self._market_combo(
            row1, "Tier", self._market_tier_var, MARKET_TIER_VALUES, 6
        ).pack(side=tk.LEFT, padx=(0, 12))
        self._market_combo(
            row1, "Enchant", self._market_enchant_var, MARKET_ENCHANT_VALUES, 6
        ).pack(side=tk.LEFT, padx=(0, 12))
        self._market_combo(
            row1, "Quality", self._market_quality_var, MARKET_QUALITY_VALUES, 6
        ).pack(side=tk.LEFT, padx=(0, 12))
        self._market_spin(
            row1,
            "Min profit",
            self._market_min_profit,
            MARKET_MIN_PROFIT_MIN,
            10_000_000,
            10_000,
            10,
        ).pack(side=tk.LEFT, padx=(0, 12))
        self._market_spin(
            row1,
            "Max age (min)",
            self._market_max_age,
            1,
            MARKET_MAX_AGE_MAX,
            60,
            7,
        ).pack(side=tk.LEFT, padx=(0, 12))
        row2 = tk.Frame(body, bg=PANEL_BG)
        row2.pack(fill=tk.X, pady=(8, 0))
        self._market_spin(
            row2,
            "Market tax",
            self._market_tax,
            4,
            8,
            1,
            5,
        ).pack(side=tk.LEFT, padx=(0, 12))
        self._check_button(
            row2, "Premium", self._market_premium, self._on_market_premium_changed
        ).pack(side=tk.LEFT)
        self._check_button(
            row2,
            "Sell order (2.5% fee)",
            self._market_setup_fee,
            self._on_market_setup_fee_changed,
        ).pack(side=tk.LEFT, padx=(12, 0))

        row3 = tk.Frame(body, bg=PANEL_BG)
        row3.pack(fill=tk.X, pady=(8, 0))
        tk.Label(
            row3, text="Buy in", bg=PANEL_BG, fg=TEXT_DIM, font=FONT_TINY
        ).pack(side=tk.LEFT, padx=(0, 8))
        for name, variable in self._market_buy_cities.items():
            self._check_button(
                row3, name, variable, self._on_market_filter_changed
            ).pack(side=tk.LEFT, padx=(0, 8))

        row4 = tk.Frame(body, bg=PANEL_BG)
        row4.pack(fill=tk.X, pady=(6, 0))
        tk.Label(
            row4, text="Sell in", bg=PANEL_BG, fg=TEXT_DIM, font=FONT_TINY
        ).pack(side=tk.LEFT, padx=(0, 8))
        for name, variable in self._market_sell_cities.items():
            self._check_button(
                row4, name, variable, self._on_market_filter_changed
            ).pack(side=tk.LEFT, padx=(0, 8))

        row5 = tk.Frame(body, bg=PANEL_BG)
        row5.pack(fill=tk.X, pady=(10, 0))
        HoverButton(
            row5,
            text="Find flips",
            command=self._find_flips,
            bg=ACCENT,
            fg=ACCENT_INK,
            border=ACCENT,
            hover_bg=ACCENT_BRIGHT,
            hover_fg=ACCENT_INK,
            font=FONT_UI,
            padx=14,
            pady=6,
            radius=RADIUS_SM,
        ).pack(side=tk.LEFT)
        self._check_button(
            row5,
            "Auto refresh",
            self._market_auto_refresh,
            self._on_market_auto_refresh_changed,
        ).pack(side=tk.LEFT, padx=(12, 0))

    def _market_combo(
        self,
        parent: tk.Misc,
        label: str,
        variable: tk.StringVar,
        values: tuple[str, ...],
        width: int,
    ) -> tk.Frame:
        row = tk.Frame(parent, bg=PANEL_BG)
        tk.Label(
            row, text=label, bg=PANEL_BG, fg=TEXT_DIM, font=FONT_TINY
        ).pack(side=tk.LEFT)
        field = RoundedField(row, fill=FIELD_BG, border=BORDER, radius=RADIUS_MD)
        field.pack(side=tk.LEFT, padx=(6, 0))
        combo = ttk.Combobox(
            field.body,
            textvariable=variable,
            values=values,
            state="readonly",
            style="Dark.TCombobox",
            font=FONT_UI,
            width=width,
        )
        combo.pack(fill=tk.BOTH, expand=True)
        combo.bind("<<ComboboxSelected>>", lambda _event: self._on_market_filter_changed())
        return row

    def _market_spin(
        self,
        parent: tk.Misc,
        label: str,
        variable: tk.IntVar,
        minimum: int,
        maximum: int,
        increment: int,
        width: int,
    ) -> tk.Frame:
        row = tk.Frame(parent, bg=PANEL_BG)
        tk.Label(
            row, text=label, bg=PANEL_BG, fg=TEXT_DIM, font=FONT_TINY
        ).pack(side=tk.LEFT)
        field = RoundedField(row, fill=FIELD_BG, border=BORDER, radius=RADIUS_MD)
        field.pack(side=tk.LEFT, padx=(6, 0))
        spinbox = tk.Spinbox(
            field.body,
            textvariable=variable,
            from_=minimum,
            to=maximum,
            increment=increment,
            width=width,
            justify="right",
            font=FONT_MONO,
            bg=FIELD_BG,
            fg=TEXT,
            buttonbackground=FIELD_BG,
            insertbackground=TEXT,
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            highlightbackground=FIELD_BG,
            highlightcolor=FIELD_BG,
            activebackground=FIELD_HOVER,
            command=self._on_market_filter_changed,
        )
        spinbox.pack(fill=tk.BOTH, expand=True)
        spinbox.bind("<FocusOut>", self._on_market_filter_changed)
        spinbox.bind("<Return>", self._on_market_filter_changed)
        return row

    def _build_market_table(self, parent: tk.Misc) -> None:
        card = RoundedFrame(
            parent, fill=PANEL_BG, border=BORDER_SOFT, radius=RADIUS_LG
        )
        card.pack(fill=tk.BOTH, expand=True)
        body = tk.Frame(card, bg=PANEL_BG)
        body.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)
        vertical = ttk.Scrollbar(
            body, orient="vertical", style="Dark.Vertical.TScrollbar"
        )
        horizontal = ttk.Scrollbar(body, orient="horizontal")
        tree = ttk.Treeview(
            body,
            columns=("add",) + tuple(name for name, _label in MARKET_HEADINGS),
            show="headings",
            style="Overview.Treeview",
            height=8,
            selectmode="browse",
            yscrollcommand=vertical.set,
            xscrollcommand=horizontal.set,
        )
        vertical.configure(command=tree.yview)
        horizontal.configure(command=tree.xview)
        tree.heading("add", text="+", anchor="center")
        tree.column("add", width=26, minwidth=24, stretch=False, anchor="center")
        widths = {
            "item": 220,
            "tier": 38,
            "ench": 38,
            "quality": 46,
            "city": 84,
            "buy": 74,
            "sell_city": 84,
            "sell": 74,
            "each": 80,
            "total": 84,
            "size": 36,
            "age": 46,
        }
        for name, label in MARKET_HEADINGS:
            tree.heading(
                name,
                text=label,
                anchor="center" if name not in ("item", "city", "sell_city") else "w",
                command=lambda column=name: self._sort_market_table(column),
            )
            tree.column(
                name,
                width=widths[name],
                minwidth=160 if name == "item" else 40,
                stretch=name == "item",
                anchor="center" if name not in ("item", "city", "sell_city") else "w",
            )
        tree.tag_configure("even", background=PANEL_BG, foreground=TEXT)
        tree.tag_configure("odd", background=FIELD_BG, foreground=TEXT)
        tree.tag_configure("loss-even", background=PANEL_BG, foreground=DANGER)
        tree.tag_configure("loss-odd", background=FIELD_BG, foreground=DANGER)
        tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vertical.pack(side=tk.RIGHT, fill=tk.Y)
        horizontal.pack(side=tk.BOTTOM, fill=tk.X)
        tree.bind("<Button-1>", self._on_market_tree_click)
        tree.bind("<Double-Button-1>", self._on_market_tree_double_click)
        self._market_empty_label = tk.Label(
            parent,
            textvariable=self._market_empty_var,
            bg=BG,
            fg=TEXT_FAINT,
            font=FONT_TINY,
            justify=tk.LEFT,
            anchor="w",
            wraplength=900,
        )
        self._market_tree = tree

    def _build_market_cart(self, parent: tk.Misc) -> None:
        card = RoundedFrame(
            parent, fill=PANEL_BG, border=BORDER_SOFT, radius=RADIUS_LG
        )
        card.pack(fill=tk.X, pady=(10, 0))
        self._market_cart_card = card
        tk.Label(
            card, text="CART", bg=PANEL_BG, fg=TEXT_FAINT, font=FONT_SECTION
        ).pack(anchor="w", padx=12, pady=(9, 4))
        body = tk.Frame(card, bg=PANEL_BG)
        body.pack(fill=tk.X, padx=12, pady=(0, 10))
        tree = ttk.Treeview(
            body,
            columns=("item", "tier", "ench", "quality", "buy", "sell", "profit", "size"),
            show="headings",
            style="Overview.Treeview",
            height=3,
            selectmode="browse",
        )
        for name, label, width, anchor in (
            ("item", "Item", 210, "w"),
            ("tier", "Tier", 38, "center"),
            ("ench", "Ench", 38, "center"),
            ("quality", "Qual", 46, "center"),
            ("buy", "Buy cost", 95, "e"),
            ("sell", "Sell value", 95, "e"),
            ("profit", "Profit total", 95, "e"),
            ("size", "Size", 40, "center"),
        ):
            tree.heading(name, text=label, anchor=anchor)
            tree.column(name, width=width, minwidth=60, stretch=name == "item", anchor=anchor)
        tree.tag_configure("even", background=PANEL_BG, foreground=TEXT)
        tree.tag_configure("odd", background=FIELD_BG, foreground=TEXT)
        tree.pack(fill=tk.X)
        totals = tk.Frame(body, bg=PANEL_BG)
        totals.pack(fill=tk.X, pady=(6, 0))
        for label, variable in (
            ("Buy cost", self._market_cart_buy_var),
            ("Sell value", self._market_cart_sell_var),
            ("Profit total", self._market_cart_profit_var),
            ("Size", self._market_cart_size_var),
        ):
            tk.Label(
                totals, text=f"{label}:", bg=PANEL_BG, fg=TEXT_DIM, font=FONT_TINY
            ).pack(side=tk.LEFT)
            tk.Label(
                totals,
                textvariable=variable,
                bg=PANEL_BG,
                fg=TEXT,
                font=FONT_MONO,
            ).pack(side=tk.LEFT, padx=(4, 16))
        HoverButton(
            totals,
            text="Clear cart",
            command=self._clear_cart,
            bg=FIELD_BG,
            fg=TEXT,
            border=BORDER,
            hover_bg=FIELD_HOVER,
            hover_fg=ACCENT_BRIGHT,
            font=FONT_TINY,
            padx=12,
            pady=5,
            radius=RADIUS_SM,
        ).pack(side=tk.RIGHT)
        HoverButton(
            totals,
            text="Remove",
            command=self._remove_cart_row,
            bg=FIELD_BG,
            fg=TEXT,
            border=BORDER,
            hover_bg=FIELD_HOVER,
            hover_fg=ACCENT_BRIGHT,
            font=FONT_TINY,
            padx=12,
            pady=5,
            radius=RADIUS_SM,
        ).pack(side=tk.RIGHT, padx=(0, 8))
        self._market_cart_tree = tree

    def _build_market_log(self, parent: tk.Misc) -> None:
        card = RoundedFrame(
            parent, fill=PANEL_BG, border=BORDER_SOFT, radius=RADIUS_LG
        )
        card.pack(fill=tk.X, pady=(10, 0))
        head = tk.Frame(card, bg=PANEL_BG)
        head.pack(fill=tk.X, padx=12, pady=(9, 6))
        tk.Label(
            head, text="LOG", bg=PANEL_BG, fg=TEXT_FAINT, font=FONT_SECTION
        ).pack(side=tk.LEFT)
        self._check_button(
            head,
            "Market watch",
            self._market_watch_enabled,
            self._on_market_watch_changed,
        ).pack(side=tk.LEFT, padx=(12, 0))
        tk.Label(
            head,
            text=f"dump: {MARKET_WATCH.dump_path}",
            bg=PANEL_BG,
            fg=TEXT_FAINT,
            font=FONT_TINY,
        ).pack(side=tk.RIGHT)
        field = RoundedField(card, fill=FIELD_BG, border=BORDER, radius=RADIUS_MD)
        field.pack(fill=tk.X, padx=12, pady=(0, 8))
        text = tk.Text(
            field.body,
            height=5,
            wrap=tk.NONE,
            bg=FIELD_BG,
            fg=TEXT,
            insertbackground=TEXT,
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            highlightbackground=FIELD_BG,
            highlightcolor=FIELD_BG,
            font=FONT_MONO,
            state=tk.DISABLED,
        )
        text.pack(fill=tk.BOTH, expand=True)
        actions = tk.Frame(card, bg=PANEL_BG)
        actions.pack(fill=tk.X, padx=12, pady=(0, 10))
        HoverButton(
            actions,
            text="Save market dump",
            command=self._save_market_dump,
            bg=FIELD_BG,
            fg=TEXT,
            border=BORDER,
            hover_bg=FIELD_HOVER,
            hover_fg=ACCENT_BRIGHT,
            font=FONT_TINY,
            padx=12,
            pady=5,
            radius=RADIUS_SM,
        ).pack(side=tk.RIGHT)
        HoverButton(
            actions,
            text="Clear",
            command=self._clear_market,
            bg=FIELD_BG,
            fg=TEXT,
            border=BORDER,
            hover_bg=FIELD_HOVER,
            hover_fg=ACCENT_BRIGHT,
            font=FONT_TINY,
            padx=12,
            pady=5,
            radius=RADIUS_SM,
        ).pack(side=tk.RIGHT, padx=(0, 8))
        self._market_log_text = text

    # -- settings -------------------------------------------------------

    def _market_max_age_value(self) -> int:
        """Return the maximum price age in minutes, 1 to the maximum."""
        try:
            value = int(self._market_max_age.get())
        except (tk.TclError, ValueError):
            return MARKET_MAX_AGE_DEFAULT
        return max(1, min(MARKET_MAX_AGE_MAX, value))

    def _on_market_filter_changed(self, _event: Any = None) -> None:
        """Clamp the filter values, save them and rebuild the table."""
        self._market_max_age.set(self._market_max_age_value())
        self._schedule_settings_save()
        self._find_flips()

    def _on_market_auto_refresh_changed(self) -> None:
        """Start or stop the 2 s refresh with the switch."""
        if self._market_auto_refresh.get() and self._market_watch_enabled.get():
            self._start_market_auto_refresh()
        else:
            self._stop_market_auto_refresh()
        self._schedule_settings_save()
        self._find_flips()

    def _on_market_setup_fee_changed(self) -> None:
        """Recompute the sell profit with or without the 2.5% fee."""
        self._schedule_settings_save()
        self._find_flips()
        self._render_flips()

    # -- flips and table ------------------------------------------------

    def _find_flips(self) -> None:
        """Recompute the flips from the stored prices and redraw the table."""
        now = int(time.time() * 1000)
        max_age = self._market_max_age_value()
        try:
            all_flips = flips(
                MARKET_FEED.offers(),
                self._market_tax_value() / 100.0,
                -1e18,
                now_ms=now,
                setup_fee=bool(self._market_setup_fee.get()),
                max_age_minutes=max_age,
            )
        except Exception:
            all_flips = []
        fresh = {flip.city_offer.key: flip for flip in all_flips}
        for key, flip in list(self._market_cart.items()):
            if key in fresh:
                self._market_cart[key] = fresh[key]
        for key, flip in list(self._market_cart.items()):
            if flip.age_minutes > max_age:
                del self._market_cart[key]
        visible = [
            flip for flip in all_flips if self._market_flip_matches(flip, max_age)
        ]
        key = MARKET_SORT_KEYS.get(
            self._market_sort_column, MARKET_SORT_KEYS["total"]
        )
        visible.sort(key=key, reverse=self._market_sort_reverse)
        self._market_flips = visible[:MAX_MARKET_ROWS]
        self._render_market_table()
        self._render_cart()

    def _market_flip_matches(self, flip: MarketFlip, max_age: int) -> bool:
        city = flip.city_offer
        if flip.age_minutes > max_age:
            return False
        tier = self._market_tier_var.get()
        if tier != "All" and str(offer_tier(city)) != tier:
            return False
        enchant = self._market_enchant_var.get()
        if enchant != "All" and str(offer_enchantment(city)) != enchant:
            return False
        quality = self._market_quality_var.get()
        if quality != "All" and str(city.quality) != quality:
            return False
        location = city.location or ""
        variable = self._market_buy_cities.get(location)
        if variable is None or not variable.get():
            return False
        sell_location = sell_city_name(flip.sell_offer) or ""
        variable = self._market_sell_cities.get(sell_location)
        if variable is None or not variable.get():
            return False
        return flip.total_profit_silver >= self._market_min_profit_value()

    def _sort_market_table(self, column: str) -> None:
        """Sort by one column, or reverse the order on a second click."""
        if column not in MARKET_SORT_KEYS:
            return
        if self._market_sort_column == column:
            self._market_sort_reverse = not self._market_sort_reverse
        else:
            self._market_sort_column = column
            self._market_sort_reverse = False
        self._find_flips()

    def _market_heading_text(self, column: str) -> str:
        label = dict(MARKET_HEADINGS).get(column, column)
        if column != self._market_sort_column:
            return label
        return f"{label} {'▼' if self._market_sort_reverse else '▲'}"

    def _render_market_table(self) -> None:
        tree = self._market_tree
        if tree is None:
            return
        for name, _label in MARKET_HEADINGS:
            tree.heading(name, text=self._market_heading_text(name))
        for iid in tree.get_children():
            tree.delete(iid)
        self._market_row_flips = {}
        for index, flip in enumerate(self._market_flips):
            iid = f"flip-{index}"
            even = index % 2 == 0
            if flip.total_profit_silver < 0:
                tag = "loss-even" if even else "loss-odd"
            else:
                tag = "even" if even else "odd"
            tree.insert(
                "",
                tk.END,
                iid=iid,
                values=self._market_row_values(flip),
                tags=(tag,),
            )
            self._market_row_flips[iid] = flip
        self._set_market_empty(
            "" if self._market_flips else self._empty_market_message()
        )

    def _set_market_empty(self, message: str) -> None:
        """Show or hide the line under the table."""
        self._market_empty_var.set(message)
        label = self._market_empty_label
        if label is None:
            return
        if message:
            if not label.winfo_manager():
                cart = getattr(self, "_market_cart_card", None)
                if cart is not None and cart.winfo_manager():
                    label.pack(anchor="w", pady=(8, 0), before=cart)
                else:
                    label.pack(anchor="w", pady=(8, 0))
        elif label.winfo_manager():
            label.pack_forget()

    def _empty_market_message(self) -> str:
        """Return the line that says what the empty table is missing."""
        offers = MARKET_FEED.offers()
        if not offers:
            return EMPTY_NO_PRICES
        has_city = any(is_city_offer(offer) for offer in offers)
        has_order = any(is_buy_order(offer) for offer in offers)
        if has_order and not has_city:
            return EMPTY_NO_SELL_OFFERS
        if has_city and not has_order:
            return EMPTY_NO_BUY_ORDERS
        if not has_city and not has_order:
            return EMPTY_NO_PRICES
        max_age = self._market_max_age_value()
        now = int(time.time() * 1000)
        if all((now - offer.seen_at_ms) // 60000 > max_age for offer in offers):
            return EMPTY_OLD
        near = self._near_miss_line(offers)
        if near is not None:
            return near
        return EMPTY_NO_MATCH

    def _near_miss_line(self, offers: list[MarketOffer]) -> str | None:
        """Name the closest buy and sell pair and the side that is missing."""
        cities = [offer for offer in offers if is_city_offer(offer)]
        orders = [offer for offer in offers if is_buy_order(offer)]
        mismatch: tuple[MarketOffer, MarketOffer] | None = None
        first_miss: tuple[MarketOffer, MarketOffer, str] | None = None
        eligible = False
        for city in cities:
            for order in orders:
                if item_key(city) != item_key(order):
                    continue
                if offer_enchantment(city) != offer_enchantment(order):
                    if mismatch is None:
                        mismatch = (city, order)
                    continue
                miss: str | None = None
                if (order.quality or 0) > (city.quality or 0):
                    miss = "quality"
                else:
                    buy_city = city.location or "-"
                    sell_city = sell_city_name(order) or "-"
                    if buy_city == sell_city:
                        miss = "same_city"
                    else:
                        buy_var = self._market_buy_cities.get(buy_city)
                        if buy_var is None or not buy_var.get():
                            miss = "buy_city"
                        else:
                            sell_var = self._market_sell_cities.get(sell_city)
                            if sell_var is None or not sell_var.get():
                                miss = "sell_city"
                if miss is not None:
                    if first_miss is None:
                        first_miss = (city, order, miss)
                    continue
                eligible = True
        if eligible:
            return None
        if first_miss is not None:
            return self._miss_line(*first_miss)
        if mismatch is not None:
            return self._miss_line(mismatch[0], mismatch[1], "enchantment")
        if cities:
            return self._miss_line(cities[0], None, "no_buy_order")
        return None

    def _miss_line(
        self, city: MarketOffer, order: MarketOffer | None, field: str
    ) -> str:
        """Return one near-miss line with the item, the city and the field."""
        name = item_name(city.item_group_type_id, city.item_type_id)
        tier_value = offer_tier(city)
        tier = f"T{tier_value}" if tier_value is not None else "-"
        quality = quality_label(city.quality)
        buy_city = city.location or "-"
        sell_city = sell_city_name(order) if order is not None else "-"
        if field == "enchantment" and order is not None:
            city_enchant = offer_enchantment(city)
            order_enchant = offer_enchantment(order)
            city_enchant_text = city_enchant if city_enchant is not None else "-"
            order_enchant_text = order_enchant if order_enchant is not None else "-"
            return (
                f"No match: {tier} {name} ({quality}) in {buy_city}: the city "
                f"offer has enchantment {city_enchant_text}, the buy order "
                f"has {order_enchant_text}."
            )
        if field == "quality" and order is not None:
            return (
                f"No match: {tier} {name} in {buy_city}: the city offer has "
                f"quality {quality}, the buy order wants "
                f"{quality_label(order.quality)} or better."
            )
        if field == "same_city":
            return (
                f"No match: {tier} {name} ({quality}): the buy and sell city "
                f"are both {buy_city}."
            )
        if field == "buy_city":
            return (
                f"No match: {tier} {name} ({quality}) in {buy_city}: no sell "
                f"offer in {buy_city} (the Buy in box is off)."
            )
        if field == "sell_city":
            return (
                f"No match: {tier} {name} ({quality}) in {buy_city}: no buy "
                f"order in {sell_city} (the Sell in box is off)."
            )
        return (
            f"No match: {tier} {name} ({quality}) in {buy_city}: no buy order "
            f"in {buy_city}."
        )

    def _market_row_values(self, flip: MarketFlip) -> tuple[str, ...]:
        city = flip.city_offer
        sell = flip.sell_offer
        name = item_name(city.item_group_type_id, city.item_type_id)
        tier = offer_tier(city)
        enchant = offer_enchantment(city)
        return (
            "+",
            name,
            str(tier) if tier is not None else "-",
            str(enchant) if enchant is not None else "-",
            quality_short(city.quality),
            city.location or "-",
            f"{city.unit_price_silver:,.0f}",
            sell_city_name(sell) or "-",
            f"{sell.unit_price_silver:,.0f}",
            f"{flip.unit_profit_silver:,.0f}",
            f"{flip.total_profit_silver:,.0f}",
            str(flip.size),
            f"{flip.age_minutes} min",
        )

    def _market_cell_text(self, row_id: str, column_id: str) -> str:
        """Return one table cell as text, for the copy action."""
        tree = self._market_tree
        if tree is None or not row_id:
            return ""
        try:
            index = int(str(column_id).lstrip("#")) - 1
        except ValueError:
            return ""
        values = tree.item(row_id, "values")
        if 0 <= index < len(values):
            return str(values[index])
        return ""

    def _copy_market_cell(self, row_id: str, column_id: str) -> str:
        """Copy one cell to the clipboard and show it in the status bar."""
        text = self._market_cell_text(row_id, column_id)
        if not text:
            return ""
        try:
            self._root.clipboard_clear()
            self._root.clipboard_append(text)
        except tk.TclError:
            pass
        self.set_status(f"Copied: {text}")
        return text

    def _on_market_tree_click(self, event: tk.Event[Any]) -> str:
        tree = self._market_tree
        if tree is None:
            return ""
        if tree.identify_region(event.x, event.y) != "cell":
            return ""
        row = tree.identify_row(event.y)
        column = tree.identify_column(event.x)
        if not row:
            return ""
        if column == "#1":
            self._add_flip_to_cart(row)
            return "break"
        self._copy_market_cell(row, column)
        return "break"

    def _on_market_tree_double_click(self, event: tk.Event[Any]) -> str:
        tree = self._market_tree
        if tree is None:
            return ""
        row = tree.identify_row(event.y)
        if row:
            self._add_flip_to_cart(row)
        return "break"

    # -- cart -----------------------------------------------------------

    def _add_flip_to_cart(self, row_id: str) -> MarketFlip | None:
        """Add the flip of one table row to the cart."""
        flip = self._market_row_flips.get(row_id)
        if flip is None:
            return None
        self._market_cart[flip.city_offer.key] = flip
        self._render_cart()
        name = item_name(
            flip.city_offer.item_group_type_id, flip.city_offer.item_type_id
        )
        self.set_status(f"Added to cart: {name}")
        return flip

    def _render_cart(self) -> None:
        tree = self._market_cart_tree
        if tree is None:
            return
        for iid in tree.get_children():
            tree.delete(iid)
        self._cart_row_keys = {}
        for index, (key, flip) in enumerate(self._market_cart.items()):
            iid = f"cart-{index}"
            buy_cost = flip.city_offer.unit_price_silver * flip.size
            sell_value = flip.sell_offer.unit_price_silver * flip.size
            city = flip.city_offer
            tier = offer_tier(city)
            enchant = offer_enchantment(city)
            tree.insert(
                "",
                tk.END,
                iid=iid,
                values=(
                    item_name(city.item_group_type_id, city.item_type_id),
                    str(tier) if tier is not None else "-",
                    str(enchant) if enchant is not None else "-",
                    quality_short(city.quality),
                    f"{buy_cost:,.0f}",
                    f"{sell_value:,.0f}",
                    f"{flip.total_profit_silver:,.0f}",
                    str(flip.size),
                ),
                tags=("even" if index % 2 == 0 else "odd",),
            )
            self._cart_row_keys[iid] = key
        buy, sell, profit, size = self._cart_totals()
        self._market_cart_buy_var.set(f"{buy:,.0f}")
        self._market_cart_sell_var.set(f"{sell:,.0f}")
        self._market_cart_profit_var.set(f"{profit:,.0f}")
        self._market_cart_size_var.set(str(size))

    def _cart_totals(self) -> tuple[float, float, float, int]:
        """Return the buy cost, sell value, profit total and size of the cart."""
        buy = sum(
            flip.city_offer.unit_price_silver * flip.size
            for flip in self._market_cart.values()
        )
        sell = sum(
            flip.sell_offer.unit_price_silver * flip.size
            for flip in self._market_cart.values()
        )
        profit = sum(flip.total_profit_silver for flip in self._market_cart.values())
        size = sum(flip.size for flip in self._market_cart.values())
        return buy, sell, profit, size

    def _remove_cart_row(self) -> None:
        """Remove the selected cart row."""
        tree = self._market_cart_tree
        if tree is None:
            return
        selection = tree.selection()
        if not selection:
            return
        key = self._cart_row_keys.get(selection[0])
        if key is not None:
            self._market_cart.pop(key, None)
        self._render_cart()

    def _clear_cart(self) -> None:
        """Drop every cart row."""
        self._market_cart.clear()
        self._render_cart()

    # -- log and timers -------------------------------------------------

    def _render_market_log(self) -> None:
        """Show the watch summary, the offer count and the dump path."""
        text = getattr(self, "_market_log_text", None)
        if text is None:
            return
        rows = (
            f"dump: {MARKET_WATCH.dump_path}",
            f"offers: {len(MARKET_FEED.offers())}",
            *MARKET_WATCH.summary_lines(),
        )
        if rows == getattr(self, "_market_log_shown", ()):
            return
        self._market_log_shown = rows
        self._write_market_text(text, "\n".join(rows), scroll=True)

    def _clear_market(self) -> None:
        """Clear the watch, the prices, the table, the cart and the log."""
        MARKET_WATCH.clear()
        MARKET_FEED.clear()
        self._market_cart.clear()
        self._market_flips = []
        self._market_row_flips = {}
        self._market_log_shown = ()
        self._render_market_table()
        self._render_cart()
        self._render_market_log()

    def _sync_market_tab(self) -> None:
        """Match the shared watch to the switch and run the timers."""
        try:
            enabled = bool(self._market_watch_enabled.get())
        except tk.TclError:
            enabled = False
        if not enabled and getattr(self, "_market_watch_was_on", False):
            try:
                MARKET_FEED.save()
            except Exception:
                pass
        self._market_watch_was_on = enabled
        MARKET_WATCH.set_enabled(enabled)
        if not enabled:
            self._cancel_market_tick()
            self._stop_market_auto_refresh()
            self._render_market_log()
            return
        if getattr(self, "_market_tick_after", None) is None:
            self._market_tick_after = self._root.after(
                MARKET_WATCH_REDRAW_MS, self._market_watch_tick
            )
        self._start_market_auto_refresh()

    def _market_tab_tick(self) -> None:
        """Refresh the log at most twice a second while the watch is on."""
        self._market_tick_after = None
        try:
            enabled = bool(self._market_watch_enabled.get())
        except tk.TclError:
            enabled = False
        if not enabled:
            return
        self._render_market_log()
        self._market_tick_after = self._root.after(
            MARKET_WATCH_REDRAW_MS, self._market_watch_tick
        )

    def _start_market_auto_refresh(self) -> None:
        if not self._market_auto_refresh.get():
            return
        if getattr(self, "_market_auto_after", None) is not None:
            return
        self._market_auto_after = self._root.after(
            MARKET_AUTO_REFRESH_MS, self._market_auto_tick
        )

    def _stop_market_auto_refresh(self) -> None:
        pending = getattr(self, "_market_auto_after", None)
        self._market_auto_after = None
        if pending is None:
            return
        try:
            self._root.after_cancel(pending)
        except (AttributeError, tk.TclError):
            pass

    def _market_auto_tick(self) -> None:
        self._market_auto_after = None
        try:
            watch_on = bool(self._market_watch_enabled.get())
            auto_on = bool(self._market_auto_refresh.get())
        except tk.TclError:
            return
        if not (watch_on and auto_on):
            return
        self._find_flips()
        self._market_auto_after = self._root.after(
            MARKET_AUTO_REFRESH_MS, self._market_auto_tick
        )
