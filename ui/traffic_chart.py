"""Compact graph of received lab probes and the delay queue."""

import tkinter as tk

import customtkinter as ctk

SERIES = (("inbound", "success", None), ("outbound", "accent", None), ("queue", "text_muted", (3, 3)))


class TrafficChart(ctk.CTkFrame):
    def __init__(self, parent, ui, height: int) -> None:
        super().__init__(parent, fg_color="transparent")
        self.ui = ui
        self._samples: tuple[tuple[int, int, int], ...] = ()
        legend = ctk.CTkFrame(self, fg_color="transparent")
        legend.pack(fill="x")
        self._labels = []
        for key, color, _ in SERIES:
            label = ctk.CTkLabel(legend, text_color=ui.color(color), height=18, font=ui.theme.font(11))
            label.pack(side="left", padx=(0, 12))
            self._labels.append((label, key))
        self.retranslate()
        self._chart = tk.Canvas(self, height=height, width=1, background=ui.color("surface_alt"),
                                highlightthickness=0)
        self._chart.pack(fill="x", expand=True)
        self._chart.bind("<Configure>", self._draw_series)

    def retranslate(self) -> None:
        for label, key in self._labels:
            label.configure(text=self.ui.t(f"lab.{key}"))

    def set_samples(self, samples: tuple[tuple[int, int, int], ...]) -> None:
        self._samples = samples
        self._draw_series()

    def _draw_series(self, _event=None) -> None:
        chart = self._chart
        chart.delete("all")
        width, height = chart.winfo_width() - 2, chart.winfo_height() - 2
        if width < 10 or height < 10 or not self._samples:
            return
        probe_max = max(4, max(max(sample[:2]) for sample in self._samples))
        queue_max = max(4, max(sample[2] for sample in self._samples))
        lane = height / len(SERIES)
        for column, (_, color, dash) in enumerate(SERIES):
            bottom = (column + 1) * lane - 2
            maximum = queue_max if column == 2 else probe_max
            chart.create_line(4, bottom, width - 4, bottom, fill=self.ui.color("border"))
            points = [(4 + index * (width - 8) / max(1, len(self._samples) - 1),
                       bottom - sample[column] * (lane - 4) / maximum)
                      for index, sample in enumerate(self._samples)]
            if len(points) == 1:
                x, y = points[0]
                chart.create_oval(x - 2, y - 2, x + 2, y + 2, fill=self.ui.color(color), outline="")
            else:
                chart.create_line(*points, fill=self.ui.color(color), width=2, dash=dash)
