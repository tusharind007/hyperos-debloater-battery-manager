"""Tkinter/ttk 3-column GUI for HyperOS Debloater & Battery Manager.

Inspired by the classic Xiaomi ADB/Fastboot Tools layout, updated for
HyperOS 4.0 / Android 17 (smart suspend + appops + Doze + battery tweaks).
"""

from __future__ import annotations

import datetime
import json
import os
import queue
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import Callable, Dict, List, Optional, Set

from adb_engine import AdbEngine, DeviceInfo, PackageEntry
from updater import UpdateCheckResult, check_for_updates

APP_TITLE = "HyperOS Debloater & Battery Manager"
APP_VERSION = "1.2.0"

UNCHECKED = "☐"
CHECKED = "☑"


class HyperOSManagerApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(f"{APP_TITLE} v{APP_VERSION}")
        self.root.geometry("1260x760")
        self.root.minsize(1060, 650)

        self.engine = AdbEngine()
        self._apply_window_icon()
        self.ui_queue: "queue.Queue[Callable[[], None]]" = queue.Queue()
        self.busy = False
        self._prompted_adb_download = False
        self._latest_update: Optional[UpdateCheckResult] = None
        self.auto_check_updates_var = tk.BooleanVar(value=self._load_pref("auto_check_updates", True))

        # In-memory state
        self.device_info = DeviceInfo()
        self.all_packages: List[PackageEntry] = []
        self.debloat_checked: Set[str] = set()
        self.restore_checked: Set[str] = set()
        self.settings_state: List[Dict[str, str]] = []
        self.settings_checked: Set[str] = set()
        self.doze_whitelist: List[str] = []
        self.doze_checked: Set[str] = set()

        self._setup_style()
        self._build_menu()
        self._build_layout()

        # Start UI queue poller
        self.root.after(80, self._poll_queue)
        # Auto-connect on startup
        self.root.after(200, self.refresh_all)
        # Non-blocking update notification check on startup (if enabled)
        if self.auto_check_updates_var.get():
            self.root.after(1600, lambda: self.action_check_updates(silent=True))

    # ------------------------------------------------------------------ Styling
    def _apply_window_icon(self) -> None:
        ico = self.engine.base_dir / "assets" / "app.ico"
        if not ico.is_file():
            return
        try:
            self.root.iconbitmap(default=str(ico))
        except Exception:
            pass

    def _setup_style(self) -> None:
        style = ttk.Style(self.root)
        available = style.theme_names()
        if "vista" in available:
            style.theme_use("vista")
        elif "clam" in available:
            style.theme_use("clam")

        default_font = ("Segoe UI", 9)
        bold_font = ("Segoe UI", 9, "bold")
        self.root.option_add("*Font", default_font)

        style.configure("TLabelframe.Label", font=bold_font)
        style.configure("Treeview", rowheight=24, font=default_font)
        style.configure("Treeview.Heading", font=bold_font)
        style.configure("Accent.TButton", font=bold_font, padding=(8, 6))
        style.configure("Danger.TButton", font=bold_font, foreground="#b42318", padding=(8, 6))
        style.configure("Tool.TButton", padding=(6, 4))

    # --------------------------------------------------------------------- Menu
    def _build_menu(self) -> None:
        menubar = tk.Menu(self.root)

        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="Export Backup Snapshot (.json)...", command=self.action_export_backup)
        file_menu.add_command(label="Restore Backup Snapshot (.json)...", command=self.action_restore_backup)
        file_menu.add_separator()
        file_menu.add_command(label="Export Diagnostics Report (.txt)...", command=self.action_export_report)
        file_menu.add_command(label="Open App Folder", command=self.action_open_folder)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.root.destroy)
        menubar.add_cascade(label="File", menu=file_menu)

        device_menu = tk.Menu(menubar, tearoff=0)
        device_menu.add_command(label="Refresh Device & Packages", command=self.refresh_all)
        device_menu.add_command(label="Restart ADB Server", command=self.action_restart_adb)
        device_menu.add_separator()
        device_menu.add_command(label="Download Official ADB (Platform-Tools)...", command=self.action_download_adb)
        device_menu.add_command(label="Select Custom adb.exe...", command=self.action_select_adb)
        device_menu.add_separator()
        device_menu.add_command(label="Reboot System", command=lambda: self.action_reboot(""))
        device_menu.add_command(label="Reboot Recovery", command=lambda: self.action_reboot("recovery"))
        device_menu.add_command(label="Reboot Bootloader", command=lambda: self.action_reboot("bootloader"))
        menubar.add_cascade(label="Device", menu=device_menu)

        help_menu = tk.Menu(menubar, tearoff=0)
        help_menu.add_command(label="Check for Updates...", command=lambda: self.action_check_updates(silent=False))
        help_menu.add_checkbutton(
            label="Check for Updates on Startup",
            variable=self.auto_check_updates_var,
            command=self._save_update_pref,
        )
        help_menu.add_separator()
        help_menu.add_command(label="HyperOS 4.0 / Android 17 Notes", command=self.show_hyperos_tips)
        help_menu.add_command(label="About", command=self.show_about)
        menubar.add_cascade(label="Help", menu=help_menu)

        self.root.config(menu=menubar)

    # ------------------------------------------------------------------- Layout
    def _build_layout(self) -> None:
        # Hidden notification banner shown only when a newer GitHub release is found
        self.update_banner = tk.Frame(self.root, bg="#fff4e5", highlightthickness=1, highlightbackground="#f7b267")
        self.update_banner_var = tk.StringVar(value="")
        tk.Label(
            self.update_banner,
            textvariable=self.update_banner_var,
            bg="#fff4e5",
            fg="#7a2e0e",
            font=("Segoe UI", 9, "bold"),
            padx=12,
            pady=6,
        ).pack(side=tk.LEFT)
        ttk.Button(
            self.update_banner,
            text="Dismiss",
            style="Tool.TButton",
            command=self.update_banner.pack_forget,
        ).pack(side=tk.RIGHT, padx=(4, 10), pady=4)
        ttk.Button(
            self.update_banner,
            text="View & Download",
            style="Accent.TButton",
            command=self._open_update_page,
        ).pack(side=tk.RIGHT, padx=4, pady=4)

        self.main_container = ttk.Frame(self.root, padding=8)
        self.main_container.pack(fill=tk.BOTH, expand=True)

        self.main_container.columnconfigure(0, weight=0, minsize=270)
        self.main_container.columnconfigure(1, weight=1, minsize=560)
        self.main_container.columnconfigure(2, weight=0, minsize=230)
        self.main_container.rowconfigure(0, weight=1)

        self._build_left_panel(self.main_container)
        self._build_center_panel(self.main_container)
        self._build_right_panel(self.main_container)

    # --------------------------------------------------------------- Left Panel
    def _build_left_panel(self, parent: ttk.Frame) -> None:
        left = ttk.Frame(parent)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        left.rowconfigure(1, weight=1)
        left.columnconfigure(0, weight=1)

        # Device Info card
        info_frame = ttk.LabelFrame(left, text="Device Info", padding=10)
        info_frame.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        info_frame.columnconfigure(1, weight=1)

        self.info_vars: Dict[str, tk.StringVar] = {}
        fields = [
            ("serial", "Serial:"),
            ("model", "Model:"),
            ("codename", "Codename:"),
            ("android", "Android:"),
            ("hyperos", "HyperOS:"),
            ("battery", "Battery:"),
            ("temp", "Temp:"),
            ("refresh", "Display:"),
            ("mode", "Mode:"),
            ("users", "Profiles:"),
        ]
        for row_idx, (key, label) in enumerate(fields):
            ttk.Label(info_frame, text=label, foreground="#475467").grid(
                row=row_idx, column=0, sticky="nw", padx=(0, 8), pady=1
            )
            var = tk.StringVar(value="—")
            self.info_vars[key] = var
            lbl = ttk.Label(info_frame, textvariable=var, wraplength=170, justify="left")
            lbl.grid(row=row_idx, column=1, sticky="nw", pady=1)

        self.conn_badge = ttk.Label(info_frame, text="Checking ADB...", foreground="#667085")
        self.conn_badge.grid(row=len(fields), column=0, columnspan=2, sticky="w", pady=(8, 0))

        # Status & Log card
        status_frame = ttk.LabelFrame(left, text="Status & Log", padding=8)
        status_frame.grid(row=1, column=0, sticky="nsew")
        status_frame.rowconfigure(1, weight=1)
        status_frame.columnconfigure(0, weight=1)

        self.progress = ttk.Progressbar(status_frame, mode="determinate", maximum=100)
        self.progress.grid(row=0, column=0, sticky="ew", pady=(0, 6))

        self.log_box = scrolledtext.ScrolledText(
            status_frame, wrap=tk.WORD, width=30, height=18, font=("Consolas", 8), state="disabled"
        )
        self.log_box.grid(row=1, column=0, sticky="nsew")

        log_btns = ttk.Frame(status_frame)
        log_btns.grid(row=2, column=0, sticky="ew", pady=(6, 0))
        ttk.Button(log_btns, text="Clear Log", command=self.clear_log, style="Tool.TButton").pack(side=tk.LEFT)
        ttk.Button(log_btns, text="Copy Log", command=self.copy_log, style="Tool.TButton").pack(side=tk.RIGHT)

    # ------------------------------------------------------------- Center Panel
    def _build_center_panel(self, parent: ttk.Frame) -> None:
        center = ttk.Frame(parent)
        center.grid(row=0, column=1, sticky="nsew", padx=(0, 8))
        center.rowconfigure(0, weight=1)
        center.columnconfigure(0, weight=1)

        self.notebook = ttk.Notebook(center)
        self.notebook.grid(row=0, column=0, sticky="nsew")

        self._build_debloat_tab()
        self._build_restore_tab()
        self._build_battery_tab()
        self._build_health_tab()

    def _build_debloat_tab(self) -> None:
        tab = ttk.Frame(self.notebook, padding=8)
        self.notebook.add(tab, text="Debloater")
        tab.rowconfigure(1, weight=1)
        tab.columnconfigure(0, weight=1)

        # Toolbar: search + tier filter + quick selectors
        bar = ttk.Frame(tab)
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 6))

        ttk.Label(bar, text="Search:").pack(side=tk.LEFT, padx=(0, 4))
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self._render_debloat_tree())
        ttk.Entry(bar, textvariable=self.search_var, width=20).pack(side=tk.LEFT, padx=(0, 10))

        ttk.Label(bar, text="Filter:").pack(side=tk.LEFT, padx=(0, 4))
        self.tier_var = tk.StringVar(value="Curated (Tier 1–3)")
        tier_cb = ttk.Combobox(
            bar,
            textvariable=self.tier_var,
            state="readonly",
            width=19,
            values=[
                "Curated (Tier 1–3)",
                "Tier 1 — Ads & Telemetry",
                "Tier 2 — Store & Promo",
                "Tier 3 — Optional",
                "All Installed (Advanced)",
            ],
        )
        tier_cb.pack(side=tk.LEFT, padx=(0, 10))
        tier_cb.bind("<<ComboboxSelected>>", lambda *_: self._render_debloat_tree())

        ttk.Button(bar, text="Select T1", width=9, command=lambda: self._select_tier(1)).pack(side=tk.LEFT, padx=2)
        ttk.Button(bar, text="Select T1+T2", width=11, command=lambda: self._select_tier(2)).pack(side=tk.LEFT, padx=2)
        ttk.Button(bar, text="Clear", width=6, command=self._clear_debloat_selection).pack(side=tk.LEFT, padx=2)

        # Treeview
        tree_wrap = ttk.Frame(tab)
        tree_wrap.grid(row=1, column=0, sticky="nsew")
        tree_wrap.rowconfigure(0, weight=1)
        tree_wrap.columnconfigure(0, weight=1)

        cols = ("chk", "name", "package", "tier", "status")
        self.debloat_tree = ttk.Treeview(tree_wrap, columns=cols, show="headings", selectmode="browse")
        self.debloat_tree.heading("chk", text="")
        self.debloat_tree.heading("name", text="App Name", command=lambda: self._sort_tree(self.debloat_tree, "name"))
        self.debloat_tree.heading("package", text="Package Name", command=lambda: self._sort_tree(self.debloat_tree, "package"))
        self.debloat_tree.heading("tier", text="Tier", command=lambda: self._sort_tree(self.debloat_tree, "tier"))
        self.debloat_tree.heading("status", text="Status", command=lambda: self._sort_tree(self.debloat_tree, "status"))

        self.debloat_tree.column("chk", width=34, anchor="center", stretch=False)
        self.debloat_tree.column("name", width=190, anchor="w")
        self.debloat_tree.column("package", width=230, anchor="w")
        self.debloat_tree.column("tier", width=55, anchor="center", stretch=False)
        self.debloat_tree.column("status", width=140, anchor="center")

        self.debloat_tree.tag_configure("active", foreground="#101828")
        self.debloat_tree.tag_configure("restricted", foreground="#b54708")
        self.debloat_tree.tag_configure("disabled", foreground="#027a48")
        self.debloat_tree.tag_configure("protected", foreground="#667085")

        vsb = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.debloat_tree.yview)
        self.debloat_tree.configure(yscrollcommand=vsb.set)
        self.debloat_tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")

        self.debloat_tree.bind("<Button-1>", self._on_debloat_click)
        self.debloat_tree.bind("<space>", self._on_debloat_space)
        self.debloat_tree.bind("<<TreeviewSelect>>", self._on_debloat_select)

        # Description label
        self.pkg_desc_var = tk.StringVar(value="Click any row to toggle selection. Hover/select to view details.")
        ttk.Label(tab, textvariable=self.pkg_desc_var, foreground="#475467", wraplength=600).grid(
            row=2, column=0, sticky="w", pady=(6, 4)
        )

        # Bottom action buttons
        actions = ttk.Frame(tab)
        actions.grid(row=3, column=0, sticky="ew", pady=(2, 0))
        actions.columnconfigure(0, weight=1)
        actions.columnconfigure(1, weight=1)

        self.btn_smart_debloat = ttk.Button(
            actions,
            text="Disable / Suspend & Restrict Selected (HyperOS 4 Safe)",
            style="Danger.TButton",
            command=self.action_smart_debloat,
        )
        self.btn_smart_debloat.grid(row=0, column=0, sticky="ew", padx=(0, 4))

        self.btn_uninstall = ttk.Button(
            actions,
            text="Uninstall (User 0 — MIUI / HyperOS 1–3)",
            style="Tool.TButton",
            command=self.action_uninstall_selected,
        )
        self.btn_uninstall.grid(row=0, column=1, sticky="ew", padx=(4, 0))

    def _build_restore_tab(self) -> None:
        tab = ttk.Frame(self.notebook, padding=8)
        self.notebook.add(tab, text="Restore / Enabler")
        tab.rowconfigure(1, weight=1)
        tab.columnconfigure(0, weight=1)

        top = ttk.Frame(tab)
        top.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        ttk.Label(top, text="Disabled & Suspended packages on User 0:").pack(side=tk.LEFT)
        ttk.Button(top, text="Select All", command=self._select_all_restore, style="Tool.TButton").pack(side=tk.RIGHT, padx=2)
        ttk.Button(top, text="Clear", command=self._clear_restore, style="Tool.TButton").pack(side=tk.RIGHT, padx=2)

        wrap = ttk.Frame(tab)
        wrap.grid(row=1, column=0, sticky="nsew")
        wrap.rowconfigure(0, weight=1)
        wrap.columnconfigure(0, weight=1)

        cols = ("chk", "name", "package", "status")
        self.restore_tree = ttk.Treeview(wrap, columns=cols, show="headings", selectmode="browse")
        self.restore_tree.heading("chk", text="")
        self.restore_tree.heading("name", text="App Name")
        self.restore_tree.heading("package", text="Package Name")
        self.restore_tree.heading("status", text="Current State")

        self.restore_tree.column("chk", width=34, anchor="center", stretch=False)
        self.restore_tree.column("name", width=200, anchor="w")
        self.restore_tree.column("package", width=250, anchor="w")
        self.restore_tree.column("status", width=160, anchor="center")

        vsb = ttk.Scrollbar(wrap, orient="vertical", command=self.restore_tree.yview)
        self.restore_tree.configure(yscrollcommand=vsb.set)
        self.restore_tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        self.restore_tree.bind("<Button-1>", self._on_restore_click)

        btns = ttk.Frame(tab)
        btns.grid(row=2, column=0, sticky="ew", pady=(6, 0))
        btns.columnconfigure(0, weight=1)
        btns.columnconfigure(1, weight=1)
        ttk.Button(btns, text="Restore Selected Packages", style="Accent.TButton", command=self.action_restore_selected).grid(
            row=0, column=0, sticky="ew", padx=(0, 4)
        )
        ttk.Button(btns, text="Restore ALL Listed", style="Tool.TButton", command=self.action_restore_all).grid(
            row=0, column=1, sticky="ew", padx=(4, 0)
        )

    def _build_battery_tab(self) -> None:
        tab = ttk.Frame(self.notebook, padding=8)
        self.notebook.add(tab, text="Battery & Doze")
        tab.rowconfigure(1, weight=3)
        tab.rowconfigure(4, weight=2)
        tab.columnconfigure(0, weight=1)

        # Settings header
        sh = ttk.Frame(tab)
        sh.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        ttk.Label(sh, text="Battery & Privacy Settings", font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT)
        ttk.Button(sh, text="Select Recommended", command=self._select_recommended_settings, style="Tool.TButton").pack(side=tk.RIGHT, padx=2)
        ttk.Button(sh, text="Clear", command=self._clear_settings_selection, style="Tool.TButton").pack(side=tk.RIGHT, padx=2)

        swrap = ttk.Frame(tab)
        swrap.grid(row=1, column=0, sticky="nsew")
        swrap.rowconfigure(0, weight=1)
        swrap.columnconfigure(0, weight=1)

        scols = ("chk", "label", "current", "recommended", "impact")
        self.settings_tree = ttk.Treeview(swrap, columns=scols, show="headings", selectmode="browse")
        self.settings_tree.heading("chk", text="")
        self.settings_tree.heading("label", text="Setting")
        self.settings_tree.heading("current", text="Current")
        self.settings_tree.heading("recommended", text="Target")
        self.settings_tree.heading("impact", text="Impact")

        self.settings_tree.column("chk", width=34, anchor="center", stretch=False)
        self.settings_tree.column("label", width=290, anchor="w")
        self.settings_tree.column("current", width=80, anchor="center")
        self.settings_tree.column("recommended", width=80, anchor="center")
        self.settings_tree.column("impact", width=70, anchor="center")

        self.settings_tree.tag_configure("optimal", foreground="#027a48")
        self.settings_tree.tag_configure("needs_change", foreground="#b54708")

        svsb = ttk.Scrollbar(swrap, orient="vertical", command=self.settings_tree.yview)
        self.settings_tree.configure(yscrollcommand=svsb.set)
        self.settings_tree.grid(row=0, column=0, sticky="nsew")
        svsb.grid(row=0, column=1, sticky="ns")
        self.settings_tree.bind("<Button-1>", self._on_settings_click)

        sbtns = ttk.Frame(tab)
        sbtns.grid(row=2, column=0, sticky="ew", pady=(6, 10))
        sbtns.columnconfigure(0, weight=1)
        sbtns.columnconfigure(1, weight=1)
        ttk.Button(sbtns, text="Apply Recommended to Selected", style="Accent.TButton", command=self.action_apply_settings).grid(
            row=0, column=0, sticky="ew", padx=(0, 4)
        )
        ttk.Button(sbtns, text="Restore Defaults for Selected", style="Tool.TButton", command=self.action_restore_settings).grid(
            row=0, column=1, sticky="ew", padx=(4, 0)
        )

        # Doze whitelist header
        dh = ttk.Frame(tab)
        dh.grid(row=3, column=0, sticky="ew", pady=(0, 4))
        ttk.Label(dh, text="Doze Whitelist (Apps Exempt from Battery Sleep)", font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT)
        ttk.Button(dh, text="Select Bloat", command=self._select_doze_bloat, style="Tool.TButton").pack(side=tk.RIGHT, padx=2)

        dwrap = ttk.Frame(tab)
        dwrap.grid(row=4, column=0, sticky="nsew")
        dwrap.rowconfigure(0, weight=1)
        dwrap.columnconfigure(0, weight=1)

        dcols = ("chk", "package", "note")
        self.doze_tree = ttk.Treeview(dwrap, columns=dcols, show="headings", selectmode="browse")
        self.doze_tree.heading("chk", text="")
        self.doze_tree.heading("package", text="Package Name")
        self.doze_tree.heading("note", text="Note")

        self.doze_tree.column("chk", width=34, anchor="center", stretch=False)
        self.doze_tree.column("package", width=320, anchor="w")
        self.doze_tree.column("note", width=210, anchor="w")

        self.doze_tree.tag_configure("bloat", foreground="#b42318")

        dvsb = ttk.Scrollbar(dwrap, orient="vertical", command=self.doze_tree.yview)
        self.doze_tree.configure(yscrollcommand=dvsb.set)
        self.doze_tree.grid(row=0, column=0, sticky="nsew")
        dvsb.grid(row=0, column=1, sticky="ns")
        self.doze_tree.bind("<Button-1>", self._on_doze_click)

        dbtns = ttk.Frame(tab)
        dbtns.grid(row=5, column=0, sticky="ew", pady=(6, 0))
        ttk.Button(
            dbtns,
            text="Remove Selected from Doze Whitelist",
            style="Danger.TButton",
            command=self.action_remove_doze_whitelist,
        ).pack(fill=tk.X)

    def _build_health_tab(self) -> None:
        tab = ttk.Frame(self.notebook, padding=8)
        self.notebook.add(tab, text="Battery Health & CPU")
        tab.rowconfigure(1, weight=1)
        tab.rowconfigure(3, weight=2)
        tab.columnconfigure(0, weight=1)

        top = ttk.Frame(tab)
        top.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        ttk.Label(top, text="Battery Summary (Since Last Full Charge)", font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT)
        ttk.Button(top, text="Refresh Snapshot", command=self.action_refresh_health, style="Tool.TButton").pack(side=tk.RIGHT)

        self.battery_summary_box = scrolledtext.ScrolledText(tab, height=8, font=("Consolas", 9), state="disabled")
        self.battery_summary_box.grid(row=1, column=0, sticky="nsew", pady=(0, 8))

        ttk.Label(tab, text="Top CPU Processes (Spot Runaway Indexing / Wakelocks)", font=("Segoe UI", 9, "bold")).grid(
            row=2, column=0, sticky="w", pady=(0, 4)
        )
        self.cpu_box = scrolledtext.ScrolledText(tab, height=12, font=("Consolas", 9), state="disabled")
        self.cpu_box.grid(row=3, column=0, sticky="nsew")

    # -------------------------------------------------------------- Right Panel
    def _build_right_panel(self, parent: ttk.Frame) -> None:
        right = ttk.Frame(parent)
        right.grid(row=0, column=2, sticky="nsew")
        right.columnconfigure(0, weight=1)

        # Quick Presets
        preset_f = ttk.LabelFrame(right, text="Quick Presets", padding=8)
        preset_f.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Button(preset_f, text="One-Click Safe Battery Preset", style="Accent.TButton", command=self.action_safe_preset).pack(fill=tk.X, pady=(0, 4))
        ttk.Button(preset_f, text="Export Backup (.json)", style="Tool.TButton", command=self.action_export_backup).pack(fill=tk.X, pady=2)
        ttk.Button(preset_f, text="Restore Backup (.json)", style="Tool.TButton", command=self.action_restore_backup).pack(fill=tk.X, pady=2)
        ttk.Button(preset_f, text="Export Report (.txt)", style="Tool.TButton", command=self.action_export_report).pack(fill=tk.X, pady=(2, 0))

        # Screen Density
        dpi_f = ttk.LabelFrame(right, text="Screen Density", padding=8)
        dpi_f.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        row = ttk.Frame(dpi_f)
        row.pack(fill=tk.X, pady=(0, 4))
        ttk.Label(row, text="Value:").pack(side=tk.LEFT)
        self.dpi_var = tk.StringVar(value="")
        ttk.Entry(row, textvariable=self.dpi_var, width=8).pack(side=tk.LEFT, padx=6)
        ttk.Label(row, text="dpi").pack(side=tk.LEFT)
        ttk.Button(dpi_f, text="Apply", style="Tool.TButton", command=self.action_apply_dpi).pack(fill=tk.X, pady=2)
        ttk.Button(dpi_f, text="Reset to default", style="Tool.TButton", command=self.action_reset_dpi).pack(fill=tk.X, pady=2)

        # Screen Resolution
        res_f = ttk.LabelFrame(right, text="Screen Resolution", padding=8)
        res_f.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        r1 = ttk.Frame(res_f)
        r1.pack(fill=tk.X, pady=2)
        ttk.Label(r1, text="Width:", width=7).pack(side=tk.LEFT)
        self.res_w_var = tk.StringVar(value="")
        ttk.Entry(r1, textvariable=self.res_w_var, width=8).pack(side=tk.LEFT, padx=4)
        ttk.Label(r1, text="px").pack(side=tk.LEFT)
        r2 = ttk.Frame(res_f)
        r2.pack(fill=tk.X, pady=2)
        ttk.Label(r2, text="Height:", width=7).pack(side=tk.LEFT)
        self.res_h_var = tk.StringVar(value="")
        ttk.Entry(r2, textvariable=self.res_h_var, width=8).pack(side=tk.LEFT, padx=4)
        ttk.Label(r2, text="px").pack(side=tk.LEFT)
        ttk.Button(res_f, text="Apply", style="Tool.TButton", command=self.action_apply_res).pack(fill=tk.X, pady=(4, 2))
        ttk.Button(res_f, text="Reset to default", style="Tool.TButton", command=self.action_reset_res).pack(fill=tk.X, pady=2)

        # Device Actions
        dev_f = ttk.LabelFrame(right, text="Device Actions", padding=8)
        dev_f.grid(row=3, column=0, sticky="ew", pady=(0, 8))
        ttk.Button(dev_f, text="Refresh Device", style="Tool.TButton", command=self.refresh_all).pack(fill=tk.X, pady=2)
        ttk.Button(dev_f, text="Download Official ADB", style="Tool.TButton", command=self.action_download_adb).pack(fill=tk.X, pady=2)
        ttk.Button(dev_f, text="Restart ADB Server", style="Tool.TButton", command=self.action_restart_adb).pack(fill=tk.X, pady=2)
        ttk.Button(dev_f, text="Reboot Phone", style="Tool.TButton", command=lambda: self.action_reboot("")).pack(fill=tk.X, pady=2)

        # HyperOS 4 Tips
        tip_f = ttk.LabelFrame(right, text="HyperOS 4.0 Guide", padding=8)
        tip_f.grid(row=4, column=0, sticky="ew")
        ttk.Label(
            tip_f,
            text="Work Profile (User 10) is never touched. System apps on HyperOS 4 use safe Suspend + AppOps fallback.",
            wraplength=200,
            foreground="#475467",
        ).pack(fill=tk.X, pady=(0, 6))
        ttk.Button(tip_f, text="Manual UI Checklist", style="Tool.TButton", command=self.show_hyperos_tips).pack(fill=tk.X)

    # ------------------------------------------------------------------ Helpers
    def _post(self, fn: Callable[[], None]) -> None:
        self.ui_queue.put(fn)

    def _poll_queue(self) -> None:
        try:
            while True:
                fn = self.ui_queue.get_nowait()
                fn()
        except queue.Empty:
            pass
        self.root.after(80, self._poll_queue)

    def log(self, message: str) -> None:
        def _append() -> None:
            ts = datetime.datetime.now().strftime("%H:%M:%S")
            self.log_box.configure(state="normal")
            self.log_box.insert(tk.END, f"[{ts}] {message}\n")
            self.log_box.see(tk.END)
            self.log_box.configure(state="disabled")
        self._post(_append)

    def clear_log(self) -> None:
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", tk.END)
        self.log_box.configure(state="disabled")

    def copy_log(self) -> None:
        text = self.log_box.get("1.0", tk.END)
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.log("Log copied to clipboard.")

    def _set_progress(self, pct: float) -> None:
        self._post(lambda: self.progress.configure(value=max(0, min(100, pct))))

    def _run_bg(self, worker: Callable[[], None]) -> None:
        if self.busy:
            messagebox.showinfo(APP_TITLE, "Please wait for the current operation to finish.")
            return
        self.busy = True

        def _wrapped() -> None:
            try:
                worker()
            except Exception as exc:
                self.log(f"ERROR: {exc}")
            finally:
                self.busy = False
                self._set_progress(0)

        threading.Thread(target=_wrapped, daemon=True).start()

    def _ensure_connected(self) -> bool:
        if not self.device_info.connected:
            messagebox.showwarning(APP_TITLE, "No authorized Android device connected.\nConnect via USB and click Refresh Device.")
            return False
        return True

    # ------------------------------------------------------------ Data Refresh
    def refresh_all(self) -> None:
        def _work() -> None:
            self._set_progress(10)
            self.log("Checking ADB & device connection...")
            info = self.engine.get_device_info()
            self.device_info = info
            self._post(lambda: self._render_device_info(info))

            if not info.connected:
                self.log(info.error or "Device not connected.")
                if not self.engine.adb_path and not self._prompted_adb_download:
                    self._prompted_adb_download = True
                    self._post(self._prompt_missing_adb)
                return

            self.log(f"Connected: {info.market_name or info.model} ({info.codename}) — Android {info.android_version} / {info.hyperos_version}")
            if info.os_warning:
                self.log(f"COMPATIBILITY NOTICE: {info.os_warning}")
            self._set_progress(30)

            self.log("Scanning User 0 packages...")
            pkgs = self.engine.scan_packages(include_all_installed=True)
            self.all_packages = pkgs
            self._set_progress(65)

            self.log("Reading battery settings & Doze whitelist...")
            settings_state = self.engine.get_battery_settings_state()
            self.settings_state = settings_state
            whitelist = self.engine.get_doze_whitelist()
            self.doze_whitelist = whitelist
            self._set_progress(85)

            diag = self.engine.get_battery_diagnostics()

            self._post(self._render_debloat_tree)
            self._post(self._render_restore_tree)
            self._post(self._render_settings_tree)
            self._post(self._render_doze_tree)
            self._post(lambda: self._render_health(diag))

            curated_count = sum(1 for p in pkgs if p.tier <= 3)
            restricted_count = sum(1 for p in pkgs if p.disabled or p.suspended or p.bg_restricted)
            self.log(f"Ready: {curated_count} curated apps found ({restricted_count} disabled/restricted), {len(whitelist)} Doze-exempt.")
            self._set_progress(100)

        self._run_bg(_work)

    def _render_device_info(self, info: DeviceInfo) -> None:
        if not info.connected:
            for v in self.info_vars.values():
                v.set("—")
            if info.serial:
                self.info_vars["serial"].set(info.serial)
            self.conn_badge.configure(text=info.error or "Disconnected", foreground="#b42318")
            return

        self.info_vars["serial"].set(info.serial)
        self.info_vars["model"].set(info.market_name or info.model)
        self.info_vars["codename"].set(info.codename)
        self.info_vars["android"].set(f"{info.android_version} (SDK {info.sdk})")
        self.info_vars["hyperos"].set(info.hyperos_version or "—")
        bat = f"{info.battery_level} ({info.battery_status})" if info.battery_level else "—"
        self.info_vars["battery"].set(bat)
        self.info_vars["temp"].set(info.battery_temp or "—")
        self.info_vars["refresh"].set(f"{info.resolution} @ {info.refresh_rate}" if info.resolution else "—")
        self.info_vars["mode"].set(info.os_mode or "—")
        self.info_vars["users"].set("\n".join(info.users) if info.users else "User 0")
        if info.os_warning:
            self.conn_badge.configure(text=f"Connected — {info.os_mode} (see log)", foreground="#b54708")
        else:
            self.conn_badge.configure(text="Device connected in ADB mode!", foreground="#027a48")

        if info.density:
            self.dpi_var.set(info.density)
        if "x" in info.resolution:
            w, h = info.resolution.split("x", 1)
            self.res_w_var.set(w)
            self.res_h_var.set(h)

    def _filtered_debloat_packages(self) -> List[PackageEntry]:
        q = self.search_var.get().strip().lower()
        filt = self.tier_var.get()
        res: List[PackageEntry] = []
        for p in self.all_packages:
            if filt.startswith("Curated") and p.tier > 3:
                continue
            elif filt.startswith("Tier 1") and p.tier != 1:
                continue
            elif filt.startswith("Tier 2") and p.tier != 2:
                continue
            elif filt.startswith("Tier 3") and p.tier != 3:
                continue
            if q and q not in p.name.lower() and q not in p.package.lower() and q not in p.category.lower():
                continue
            res.append(p)
        return res

    def _render_debloat_tree(self) -> None:
        self.debloat_tree.delete(*self.debloat_tree.get_children())
        for p in self._filtered_debloat_packages():
            chk = CHECKED if p.package in self.debloat_checked else UNCHECKED
            tier_txt = f"T{p.tier}" if p.tier <= 3 else "Other"
            if p.protected_reason:
                tag = "protected"
            elif p.disabled:
                tag = "disabled"
            elif p.suspended or p.bg_restricted:
                tag = "restricted"
            else:
                tag = "active"
            self.debloat_tree.insert(
                "",
                tk.END,
                iid=p.package,
                values=(chk, p.name, p.package, tier_txt, p.status_label),
                tags=(tag,),
            )

    def _render_restore_tree(self) -> None:
        self.restore_tree.delete(*self.restore_tree.get_children())
        for p in self.all_packages:
            if p.disabled or p.suspended or p.bg_restricted:
                chk = CHECKED if p.package in self.restore_checked else UNCHECKED
                self.restore_tree.insert("", tk.END, iid=p.package, values=(chk, p.name, p.package, p.status_label))

    def _render_settings_tree(self) -> None:
        self.settings_tree.delete(*self.settings_tree.get_children())
        for it in self.settings_state:
            key = f"{it['namespace']}.{it['key']}"
            chk = CHECKED if key in self.settings_checked else UNCHECKED
            optimal = str(it["current"]) == str(it["recommended"])
            tag = "optimal" if optimal else "needs_change"
            self.settings_tree.insert(
                "",
                tk.END,
                iid=key,
                values=(chk, it["label"], it["current"], it["recommended"], it["impact"]),
                tags=(tag,),
            )

    def _render_doze_tree(self) -> None:
        self.doze_tree.delete(*self.doze_tree.get_children())
        bloat_set = set(self.engine.db.get("doze_bloat_candidates", []))
        for pkg in self.doze_whitelist:
            chk = CHECKED if pkg in self.doze_checked else UNCHECKED
            note = "Safe to remove (bloat/telemetry)" if pkg in bloat_set else "Keep if you need live notifications"
            tag = "bloat" if pkg in bloat_set else ""
            self.doze_tree.insert("", tk.END, iid=pkg, values=(chk, pkg, note), tags=(tag,) if tag else ())

    def _render_health(self, diag: Dict[str, List[str]]) -> None:
        self.battery_summary_box.configure(state="normal")
        self.battery_summary_box.delete("1.0", tk.END)
        self.battery_summary_box.insert(tk.END, "\n".join(diag.get("summary", [])) or "No battery summary available.")
        self.battery_summary_box.configure(state="disabled")

        self.cpu_box.configure(state="normal")
        self.cpu_box.delete("1.0", tk.END)
        self.cpu_box.insert(tk.END, "\n".join(diag.get("top_cpu", [])) or "No CPU snapshot available.")
        self.cpu_box.configure(state="disabled")

    # ------------------------------------------------------------ Tree Events
    def _sort_tree(self, tree: ttk.Treeview, col: str) -> None:
        items = [(tree.set(k, col).lower(), k) for k in tree.get_children("")]
        items.sort()
        for idx, (_, k) in enumerate(items):
            tree.move(k, "", idx)

    def _on_debloat_click(self, event: tk.Event) -> None:
        row_id = self.debloat_tree.identify_row(event.y)
        if not row_id:
            return
        self._toggle_debloat(row_id)

    def _on_debloat_space(self, _event: tk.Event) -> None:
        sel = self.debloat_tree.selection()
        if sel:
            self._toggle_debloat(sel[0])

    def _toggle_debloat(self, pkg: str) -> None:
        entry = next((p for p in self.all_packages if p.package == pkg), None)
        if not entry:
            return
        if entry.protected_reason:
            self.log(f"Cannot select protected package: {pkg} ({entry.protected_reason})")
            return
        if pkg in self.debloat_checked:
            self.debloat_checked.remove(pkg)
            self.debloat_tree.set(pkg, "chk", UNCHECKED)
        else:
            self.debloat_checked.add(pkg)
            self.debloat_tree.set(pkg, "chk", CHECKED)

    def _on_debloat_select(self, _event: tk.Event) -> None:
        sel = self.debloat_tree.selection()
        if not sel:
            return
        pkg = sel[0]
        entry = next((p for p in self.all_packages if p.package == pkg), None)
        if entry:
            sys_lbl = "System" if entry.is_system else "User app"
            self.pkg_desc_var.set(f"{entry.name} ({sys_lbl}, uid:{entry.uid}) — {entry.description}")

    def _select_tier(self, max_tier: int) -> None:
        for p in self.all_packages:
            if p.tier <= max_tier and not p.protected_reason and not (p.disabled or p.suspended):
                self.debloat_checked.add(p.package)
        self._render_debloat_tree()

    def _clear_debloat_selection(self) -> None:
        self.debloat_checked.clear()
        self._render_debloat_tree()

    def _on_restore_click(self, event: tk.Event) -> None:
        row_id = self.restore_tree.identify_row(event.y)
        if not row_id:
            return
        if row_id in self.restore_checked:
            self.restore_checked.remove(row_id)
            self.restore_tree.set(row_id, "chk", UNCHECKED)
        else:
            self.restore_checked.add(row_id)
            self.restore_tree.set(row_id, "chk", CHECKED)

    def _select_all_restore(self) -> None:
        for p in self.all_packages:
            if p.disabled or p.suspended or p.bg_restricted:
                self.restore_checked.add(p.package)
        self._render_restore_tree()

    def _clear_restore(self) -> None:
        self.restore_checked.clear()
        self._render_restore_tree()

    def _on_settings_click(self, event: tk.Event) -> None:
        row_id = self.settings_tree.identify_row(event.y)
        if not row_id:
            return
        if row_id in self.settings_checked:
            self.settings_checked.remove(row_id)
            self.settings_tree.set(row_id, "chk", UNCHECKED)
        else:
            self.settings_checked.add(row_id)
            self.settings_tree.set(row_id, "chk", CHECKED)

    def _select_recommended_settings(self) -> None:
        self.settings_checked.clear()
        for it in self.settings_state:
            if str(it["current"]) != str(it["recommended"]):
                self.settings_checked.add(f"{it['namespace']}.{it['key']}")
        self._render_settings_tree()

    def _clear_settings_selection(self) -> None:
        self.settings_checked.clear()
        self._render_settings_tree()

    def _on_doze_click(self, event: tk.Event) -> None:
        row_id = self.doze_tree.identify_row(event.y)
        if not row_id:
            return
        if row_id in self.doze_checked:
            self.doze_checked.remove(row_id)
            self.doze_tree.set(row_id, "chk", UNCHECKED)
        else:
            self.doze_checked.add(row_id)
            self.doze_tree.set(row_id, "chk", CHECKED)

    def _select_doze_bloat(self) -> None:
        bloat_set = set(self.engine.db.get("doze_bloat_candidates", []))
        for pkg in self.doze_whitelist:
            if pkg in bloat_set:
                self.doze_checked.add(pkg)
        self._render_doze_tree()

    # ----------------------------------------------------------------- Actions
    def action_smart_debloat(self) -> None:
        if not self._ensure_connected():
            return
        targets = [p for p in self.all_packages if p.package in self.debloat_checked]
        if not targets:
            messagebox.showinfo(APP_TITLE, "Select at least one package checkbox first.")
            return
        if not messagebox.askyesno(
            APP_TITLE,
            f"Apply safe debloat (Disable / Uninstall / HyperOS 4 Suspend+Restrict) to {len(targets)} package(s) on User 0?\n\n"
            "All actions are reversible via the 'Restore / Enabler' tab.",
        ):
            return

        def _work() -> None:
            total = len(targets)
            done_ok = 0
            for idx, entry in enumerate(targets, 1):
                status, msg = self.engine.smart_debloat(entry)
                self.log(f"[{status}] {entry.package}: {msg}")
                if status == "DISCONNECTED":
                    self.device_info.connected = False
                    self._post(lambda: self._render_device_info(DeviceInfo(error="USB disconnected mid-batch. Reconnect & refresh.")))
                    self.log(f"ABORTED after {done_ok}/{total} completed. Commands are idempotent — reconnect and re-run safely.")
                    return
                if status in ("DISABLED", "UNINSTALLED", "SUSPENDED"):
                    done_ok += 1
                self._set_progress(idx * 100 / total)
            self.debloat_checked.clear()
            self.all_packages = self.engine.scan_packages(include_all_installed=True)
            self._post(self._render_debloat_tree)
            self._post(self._render_restore_tree)
            self.log(f"Debloat batch completed ({done_ok}/{total} applied).")

        self._run_bg(_work)

    def action_uninstall_selected(self) -> None:
        if not self._ensure_connected():
            return
        targets = [p.package for p in self.all_packages if p.package in self.debloat_checked]
        if not targets:
            messagebox.showinfo(APP_TITLE, "Select at least one package first.")
            return
        if not messagebox.askyesno(
            APP_TITLE,
            f"Attempt 'pm uninstall -k --user 0' on {len(targets)} package(s)?\n\n"
            "Note: HyperOS 4.0 / Android 17 blocks this for system apps — use the Smart Debloat button instead if it fails.",
        ):
            return

        def _work() -> None:
            total = len(targets)
            for idx, pkg in enumerate(targets, 1):
                status, msg = self.engine.uninstall_user0(pkg)
                self.log(f"[{status}] {pkg}: {msg}")
                if status == "DISCONNECTED":
                    self.device_info.connected = False
                    self._post(lambda: self._render_device_info(DeviceInfo(error="USB disconnected mid-batch. Reconnect & refresh.")))
                    self.log("ABORTED: reconnect and re-run safely.")
                    return
                self._set_progress(idx * 100 / total)
            self.debloat_checked.clear()
            self.all_packages = self.engine.scan_packages(include_all_installed=True)
            self._post(self._render_debloat_tree)
            self._post(self._render_restore_tree)

        self._run_bg(_work)

    def action_restore_selected(self) -> None:
        if not self._ensure_connected():
            return
        targets = sorted(self.restore_checked)
        if not targets:
            messagebox.showinfo(APP_TITLE, "Select at least one package to restore.")
            return
        self._restore_pkgs(targets)

    def action_restore_all(self) -> None:
        if not self._ensure_connected():
            return
        targets = [p.package for p in self.all_packages if p.disabled or p.suspended or p.bg_restricted]
        if not targets:
            messagebox.showinfo(APP_TITLE, "No disabled or suspended packages found.")
            return
        if not messagebox.askyesno(APP_TITLE, f"Restore ALL {len(targets)} disabled/suspended packages on User 0?"):
            return
        self._restore_pkgs(targets)

    def _restore_pkgs(self, targets: List[str]) -> None:
        def _work() -> None:
            total = len(targets)
            for idx, pkg in enumerate(targets, 1):
                status, msg = self.engine.restore_package(pkg)
                self.log(f"[{status}] {pkg}: {msg}")
                if status == "DISCONNECTED":
                    self.device_info.connected = False
                    self._post(lambda: self._render_device_info(DeviceInfo(error="USB disconnected mid-restore. Reconnect & retry.")))
                    self.log("ABORTED: restore is idempotent — reconnect and click Restore again.")
                    return
                self._set_progress(idx * 100 / total)
            self.restore_checked.clear()
            self.all_packages = self.engine.scan_packages(include_all_installed=True)
            self._post(self._render_debloat_tree)
            self._post(self._render_restore_tree)
            self.log("Restore completed. Reboot recommended.")

        self._run_bg(_work)

    def action_apply_settings(self) -> None:
        if not self._ensure_connected():
            return
        targets = [it for it in self.settings_state if f"{it['namespace']}.{it['key']}" in self.settings_checked]
        if not targets:
            messagebox.showinfo(APP_TITLE, "Select at least one setting checkbox first.")
            return

        def _work() -> None:
            for idx, it in enumerate(targets, 1):
                ok, msg = self.engine.set_setting(it["namespace"], it["key"], str(it["recommended"]))
                self.log(f"[{'OK' if ok else 'LOCKED'}] {msg}")
                if msg.startswith("DISCONNECTED:"):
                    self.device_info.connected = False
                    self._post(lambda: self._render_device_info(DeviceInfo(error="USB disconnected. Reconnect & refresh.")))
                    return
                self._set_progress(idx * 100 / len(targets))
            self.settings_checked.clear()
            self.settings_state = self.engine.get_battery_settings_state()
            self._post(self._render_settings_tree)

        self._run_bg(_work)

    def action_restore_settings(self) -> None:
        if not self._ensure_connected():
            return
        targets = [it for it in self.settings_state if f"{it['namespace']}.{it['key']}" in self.settings_checked]
        if not targets:
            messagebox.showinfo(APP_TITLE, "Select at least one setting checkbox first.")
            return

        def _work() -> None:
            for idx, it in enumerate(targets, 1):
                ok, msg = self.engine.set_setting(it["namespace"], it["key"], str(it["default"]))
                self.log(f"[{'RESTORED' if ok else 'LOCKED'}] {msg}")
                self._set_progress(idx * 100 / len(targets))
            self.settings_checked.clear()
            self.settings_state = self.engine.get_battery_settings_state()
            self._post(self._render_settings_tree)

        self._run_bg(_work)

    def action_remove_doze_whitelist(self) -> None:
        if not self._ensure_connected():
            return
        targets = sorted(self.doze_checked)
        if not targets:
            messagebox.showinfo(APP_TITLE, "Select at least one app from the Doze whitelist.")
            return

        def _work() -> None:
            for idx, pkg in enumerate(targets, 1):
                ok, msg = self.engine.remove_from_doze_whitelist(pkg)
                self.log(f"[{'DOZE' if ok else 'WARN'}] {msg}")
                if msg.startswith("DISCONNECTED:"):
                    self.device_info.connected = False
                    self._post(lambda: self._render_device_info(DeviceInfo(error="USB disconnected. Reconnect & refresh.")))
                    return
                self._set_progress(idx * 100 / len(targets))
            self.doze_checked.clear()
            self.doze_whitelist = self.engine.get_doze_whitelist()
            self._post(self._render_doze_tree)

        self._run_bg(_work)

    def action_refresh_health(self) -> None:
        if not self._ensure_connected():
            return

        def _work() -> None:
            self.log("Refreshing battery & CPU snapshot...")
            diag = self.engine.get_battery_diagnostics()
            self._post(lambda: self._render_health(diag))
            self.log("Snapshot updated.")

        self._run_bg(_work)

    def action_safe_preset(self) -> None:
        if not self._ensure_connected():
            return
        if not messagebox.askyesno(
            APP_TITLE,
            "Apply the One-Click Safe Battery Preset?\n\n"
            "• Debloat Tier 1 (Ads, Telemetry & Meta bloat)\n"
            "• Apply High-impact battery & privacy settings\n"
            "• Remove bloat apps from Doze whitelist\n\n"
            "Work Profile (User 10) and UID 1000 apps stay untouched.",
        ):
            return

        def _work() -> None:
            t1 = [p for p in self.all_packages if p.tier == 1 and not p.protected_reason and not (p.disabled or p.suspended)]
            high_settings = [it for it in self.settings_state if it.get("impact") == "High" and str(it["current"]) != str(it["recommended"])]
            bloat_doze = [p for p in self.doze_whitelist if p in set(self.engine.db.get("doze_bloat_candidates", []))]
            total = max(1, len(t1) + len(high_settings) + len(bloat_doze))
            done = 0

            for entry in t1:
                st, msg = self.engine.smart_debloat(entry)
                self.log(f"[PRESET/{st}] {entry.package}: {msg}")
                done += 1
                self._set_progress(done * 100 / total)

            for it in high_settings:
                ok, msg = self.engine.set_setting(it["namespace"], it["key"], str(it["recommended"]))
                self.log(f"[PRESET/{'OK' if ok else 'LOCKED'}] {msg}")
                done += 1
                self._set_progress(done * 100 / total)

            for pkg in bloat_doze:
                ok, msg = self.engine.remove_from_doze_whitelist(pkg)
                self.log(f"[PRESET/DOZE] {msg}")
                done += 1
                self._set_progress(done * 100 / total)

            self.all_packages = self.engine.scan_packages(include_all_installed=True)
            self.settings_state = self.engine.get_battery_settings_state()
            self.doze_whitelist = self.engine.get_doze_whitelist()
            self._post(self._render_debloat_tree)
            self._post(self._render_restore_tree)
            self._post(self._render_settings_tree)
            self._post(self._render_doze_tree)
            self.log("One-Click Safe Battery Preset finished! Reboot once to apply.")

        self._run_bg(_work)

    def action_apply_dpi(self) -> None:
        if not self._ensure_connected():
            return
        dpi = self.dpi_var.get().strip()
        if not messagebox.askyesno(APP_TITLE, f"Set screen density to {dpi} dpi?"):
            return
        ok, msg = self.engine.set_density(dpi)
        self.log(f"[DPI] {msg}")
        if not ok:
            messagebox.showerror(APP_TITLE, msg)

    def action_reset_dpi(self) -> None:
        if not self._ensure_connected():
            return
        ok, msg = self.engine.reset_density()
        self.log(f"[DPI] {msg}")
        self.refresh_all()

    def action_apply_res(self) -> None:
        if not self._ensure_connected():
            return
        w, h = self.res_w_var.get().strip(), self.res_h_var.get().strip()
        if not messagebox.askyesno(APP_TITLE, f"Change display resolution to {w}x{h}?\n(Wrong values can make UI hard to tap; reset via USB if needed.)"):
            return
        ok, msg = self.engine.set_resolution(w, h)
        self.log(f"[RES] {msg}")
        if not ok:
            messagebox.showerror(APP_TITLE, msg)

    def action_reset_res(self) -> None:
        if not self._ensure_connected():
            return
        ok, msg = self.engine.reset_resolution()
        self.log(f"[RES] {msg}")
        self.refresh_all()

    def action_export_backup(self) -> None:
        if not self._ensure_connected():
            return
        default_name = f"hyperos_backup_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        path = filedialog.asksaveasfilename(defaultextension=".json", initialfile=default_name, filetypes=[("JSON Backup", "*.json")])
        if not path:
            return

        def _work() -> None:
            snap = self.engine.export_backup(Path(path))
            self.log(f"Backup saved: {path} ({len(snap['disabled_packages'])} disabled, {len(snap['suspended_packages'])} suspended).")

        self._run_bg(_work)

    def action_restore_backup(self) -> None:
        if not self._ensure_connected():
            return
        path = filedialog.askopenfilename(filetypes=[("JSON Backup", "*.json")])
        if not path:
            return
        if not messagebox.askyesno(APP_TITLE, "Restore packages, Doze whitelist, and settings from this backup?"):
            return

        def _work() -> None:
            ok, fail = self.engine.restore_backup(Path(path), log_cb=self.log)
            self.log(f"Backup restore finished: {ok} succeeded, {fail} skipped/locked.")
            self.all_packages = self.engine.scan_packages(include_all_installed=True)
            self.settings_state = self.engine.get_battery_settings_state()
            self.doze_whitelist = self.engine.get_doze_whitelist()
            self._post(self._render_debloat_tree)
            self._post(self._render_restore_tree)
            self._post(self._render_settings_tree)
            self._post(self._render_doze_tree)

        self._run_bg(_work)

    def action_export_report(self) -> None:
        default_name = f"hyperos_report_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
        path = filedialog.asksaveasfilename(defaultextension=".txt", initialfile=default_name, filetypes=[("Text Report", "*.txt")])
        if not path:
            return
        content = [
            f"{APP_TITLE} v{APP_VERSION}",
            f"Generated: {datetime.datetime.now().isoformat()}",
            f"Device: {self.device_info.market_name or self.device_info.model} ({self.device_info.codename})",
            f"Android: {self.device_info.android_version} | HyperOS: {self.device_info.hyperos_version}",
            "",
            "=== BATTERY SUMMARY ===",
            self.battery_summary_box.get("1.0", tk.END).strip(),
            "",
            "=== TOP CPU ===",
            self.cpu_box.get("1.0", tk.END).strip(),
            "",
            "=== LOG ===",
            self.log_box.get("1.0", tk.END).strip(),
        ]
        Path(path).write_text("\n".join(content), encoding="utf-8")
        self.log(f"Report exported: {path}")

    def action_restart_adb(self) -> None:
        def _work() -> None:
            self.log("Restarting ADB server...")
            _, msg = self.engine.restart_server()
            self.log(msg)
        self._run_bg(_work)

    def _prompt_missing_adb(self) -> None:
        if messagebox.askyesno(
            APP_TITLE,
            "Android SDK Platform-Tools (ADB) was not found on your system.\n\n"
            "Download the official latest release directly from Google (dl.google.com, ~8 MB)?\n"
            "It will be saved in a 'platform-tools' folder next to this app.",
        ):
            self.action_download_adb()

    def action_download_adb(self) -> None:
        if self.engine.adb_path:
            if not messagebox.askyesno(
                APP_TITLE,
                f"ADB is already available at:\n{self.engine.adb_path}\n\n"
                "Download/update the official Google Platform-Tools beside this app anyway?",
            ):
                return

        def _work() -> None:
            last_pct = [-1]

            def _prog(pct: float, msg: str) -> None:
                self._set_progress(pct)
                bucket = int(pct // 20)
                if bucket != last_pct[0] or pct >= 85 or pct <= 5:
                    last_pct[0] = bucket
                    self.log(msg)

            ok, msg = self.engine.download_platform_tools(progress_cb=_prog)
            self.log(f"[{'OK' if ok else 'ERROR'}] {msg}")
            if ok:
                self._post(self.refresh_all)
            else:
                self._post(lambda: messagebox.showerror(APP_TITLE, msg))

        self._run_bg(_work)

    def action_select_adb(self) -> None:
        path = filedialog.askopenfilename(title="Select adb executable", filetypes=[("ADB Executable", "adb.exe adb"), ("All files", "*.*")])
        if path:
            self.engine.set_adb_path(path)
            self.log(f"Using custom ADB: {path}")
            self.refresh_all()

    def action_reboot(self, mode: str) -> None:
        if not self._ensure_connected():
            return
        label = mode.title() if mode else "System"
        if not messagebox.askyesno(APP_TITLE, f"Reboot device into {label}?"):
            return
        _, msg = self.engine.reboot(mode)
        self.log(msg)

    def action_open_folder(self) -> None:
        folder = str(Path(__file__).resolve().parent)
        if hasattr(os, "startfile"):
            os.startfile(folder)

    def _prefs_path(self) -> Path:
        return self.engine._fallback_tools_dir() / "config.json"

    def _load_pref(self, key: str, default):
        try:
            data = json.loads(self._prefs_path().read_text(encoding="utf-8"))
            return data.get(key, default)
        except Exception:
            return default

    def _save_update_pref(self) -> None:
        path = self._prefs_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            data = {}
            if path.is_file():
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                except Exception:
                    data = {}
            data["auto_check_updates"] = bool(self.auto_check_updates_var.get())
            path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _open_update_page(self) -> None:
        if self._latest_update:
            webbrowser.open(self._latest_update.release_url)

    def action_check_updates(self, silent: bool = False) -> None:
        def _worker() -> None:
            res = check_for_updates(APP_VERSION)

            def _apply() -> None:
                if not res.ok:
                    if not silent:
                        self.log(f"[UPDATE] {res.error}")
                        messagebox.showwarning(APP_TITLE, f"Could not check for updates.\n\n{res.error}")
                    return

                if res.update_available:
                    self._latest_update = res
                    self.update_banner_var.set(
                        f"New update available: v{res.latest_version}  (you are on v{APP_VERSION})"
                    )
                    if not self.update_banner.winfo_ismapped():
                        self.update_banner.pack(side=tk.TOP, fill=tk.X, before=self.main_container)
                    self.log(f"Update available: v{res.latest_version} → {res.release_url}")
                    if not silent:
                        notes = f"\n\nRelease notes:\n{res.release_notes}" if res.release_notes else ""
                        if messagebox.askyesno(
                            "Update Available",
                            f"A new version (v{res.latest_version}) is available!\n"
                            f"You are currently running v{APP_VERSION}.{notes}\n\n"
                            "Open the GitHub download page now?",
                        ):
                            webbrowser.open(res.release_url)
                elif not silent:
                    self.log(f"Up to date (v{APP_VERSION}).")
                    messagebox.showinfo(APP_TITLE, f"You're running the latest version (v{APP_VERSION}).")

            self._post(_apply)

        threading.Thread(target=_worker, daemon=True).start()

    def show_hyperos_tips(self) -> None:
        messagebox.showinfo(
            "HyperOS 4.0 / Android 17 Checklist",
            "On HyperOS 4.0, Xiaomi blocks non-root uninstall/disable of system apps.\n"
            "This tool automatically uses safe Suspend + AppOps + Doze restrictions instead.\n\n"
            "Quick manual steps on your phone for best battery life:\n"
            "1. Settings → Fingerprints, face data & screen lock → Authorization & revocation\n"
            "   → Turn OFF 'msa' and 'System Daemon'.\n"
            "2. Settings → Apps → Manage apps → Search 'Meta'\n"
            "   → Disable Meta App Installer / Manager / Services if enabled.\n"
            "3. Switch weak-signal SIMs from 5G Auto to 4G/LTE.\n"
            "4. After a major OS update, leave phone on Wi-Fi + charger for 20–30 min\n"
            "   so Google Photos finishes re-indexing.\n"
            "5. Reboot once after applying tweaks, then turn off USB Debugging.",
        )

    def show_about(self) -> None:
        messagebox.showinfo(
            f"About {APP_TITLE}",
            f"{APP_TITLE} v{APP_VERSION}\n\n"
            "HyperOS Debloater & Battery Manager — Desktop utility for Xiaomi / POCO / Redmi phones.\n"
            "• Works on classic MIUI, HyperOS 1–3, and HyperOS 4.0 / Android 17\n"
            "• Protects UID 1000 system services & skips Work Profiles (User 10)\n"
            "• Zero third-party Python dependencies (uses standard library Tkinter)\n\n"
            "Note: All changes are reversible via the Restore tab or JSON backups.",
        )
