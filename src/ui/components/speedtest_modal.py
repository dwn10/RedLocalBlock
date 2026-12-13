"""
Modal gráfico interactivo para el Test de Velocidad Integrado (Antes / Después).
Incluye un velocímetro semicircular dinámico en vivo y un gráfico comparativo de barras
usando tk.Canvas nativo (0 dependencias externas, soporte completo Dark/Light Mode).
"""

import math
import tkinter as tk
from typing import Callable, Optional, Tuple, Union
import customtkinter as ctk

from src.models.speedtest_result import ComparativaVelocidad, ResultadoVelocidad
from src.services.speedtest_service import SpeedTestService
from src.ui.theme import COLORS, FONTS, SPACING, RADII


def _resolver_color(color: Union[str, Tuple[str, str]]) -> str:
    """Resuelve una tupla (claro, oscuro) de COLORS según el modo activo de CustomTkinter."""
    if isinstance(color, tuple):
        es_oscuro = ctk.get_appearance_mode().lower() == "dark"
        return color[1] if es_oscuro else color[0]
    return color


def _velocidad_a_fraccion(mbps: float) -> float:
    """
    Convierte Mbps a una fracción [0.0, 1.0] usando escala logarítmica suave
    (0 a 1000 Mbps) para que tanto 10 Mbps como 600 Mbps se visualicen con claridad.
    """
    if mbps <= 0:
        return 0.0
    # Escala log10(1 + mbps / 10) normalizada a 1000 Mbps
    valor = math.log10(1.0 + mbps / 10.0) / math.log10(1.0 + 1000.0 / 10.0)
    return max(0.0, min(1.0, valor))


class VelocimetroCanvas(tk.Canvas):
    """Velocímetro semicircular dinámico con interpolación suave y código de color por fase."""

    MARCAS_MBPS = [0, 10, 25, 50, 100, 250, 500, 1000]

    def __init__(self, master, width: int = 340, height: int = 195, **kwargs):
        super().__init__(
            master,
            width=width,
            height=height,
            highlightthickness=0,
            bd=0,
            **kwargs,
        )
        self._ancho = width
        self._alto = height
        self._valor_actual = 0.0
        self._valor_objetivo = 0.0
        self._fase = "idle"  # idle, ping, download, upload, done
        self._unidad = "Mbps"
        self._subtexto = "Listo para medir"
        self._anim_id: Optional[str] = None
        self.refrescar_tema()

    def refrescar_tema(self) -> None:
        """Actualiza el fondo del canvas y redibuja con la paleta activa."""
        self.configure(bg=_resolver_color(COLORS["surface"]))
        self._dibujar()

    def set_estado(self, fase: str, valor: float, subtexto: str) -> None:
        """Actualiza el objetivo del dial y activa la animación suave."""
        self._fase = fase
        self._subtexto = subtexto
        self._unidad = "ms" if fase == "ping" else "Mbps"
        self._valor_objetivo = max(0.0, valor)
        if self._anim_id is None:
            self._animar()

    def reiniciar(self) -> None:
        self._fase = "idle"
        self._unidad = "Mbps"
        self._subtexto = "Listo para medir"
        self._valor_objetivo = 0.0
        self._valor_actual = 0.0
        self._dibujar()

    def detener_animacion(self) -> None:
        if self._anim_id is not None:
            try:
                self.after_cancel(self._anim_id)
            except Exception:
                pass
            self._anim_id = None

    def _animar(self) -> None:
        self._anim_id = None
        if not self.winfo_exists():
            return

        diff = self._valor_objetivo - self._valor_actual
        if abs(diff) < 0.15:
            self._valor_actual = self._valor_objetivo
            self._dibujar()
            return

        # Suavizado exponencial fluido
        self._valor_actual += diff * 0.25
        self._dibujar()
        self._anim_id = self.after(25, self._animar)

    def _color_fase(self) -> str:
        es_oscuro = ctk.get_appearance_mode().lower() == "dark"
        if self._fase == "ping":
            return "#fbbf24" if es_oscuro else "#d97706"
        if self._fase == "download":
            return "#3b82f6" if es_oscuro else "#2563eb"
        if self._fase in ("upload", "done"):
            return "#34d399" if es_oscuro else "#047857"
        return _resolver_color(COLORS["border_input"])

    def _dibujar(self) -> None:
        self.delete("all")

        cx = self._ancho / 2
        cy = self._alto - 38
        radio = 115

        color_pista = _resolver_color(COLORS["border"])
        color_texto = _resolver_color(COLORS["text"])
        color_muted = _resolver_color(COLORS["text_muted"])
        color_activo = self._color_fase()

        bbox = (cx - radio, cy - radio, cx + radio, cy + radio)

        # Arco base (pista semicircular 180° -> 0°)
        self.create_arc(
            *bbox,
            start=0,
            extent=180,
            style=tk.ARC,
            outline=color_pista,
            width=16,
        )

        # Fracción actual en el dial
        if self._fase == "ping":
            # Ping visual: 0 ms -> 200 ms
            frac = max(0.0, min(1.0, self._valor_actual / 200.0))
        else:
            frac = _velocidad_a_fraccion(self._valor_actual)

        extent_activo = frac * 180.0
        if extent_activo > 0.5:
            self.create_arc(
                *bbox,
                start=180 - extent_activo,
                extent=extent_activo,
                style=tk.ARC,
                outline=color_activo,
                width=16,
            )

        # Marcas numéricas alrededor del semicírculo
        for marca in self.MARCAS_MBPS:
            f_marca = _velocidad_a_fraccion(float(marca))
            ang_rad = math.radians(180.0 - f_marca * 180.0)
            tx = cx + (radio + 22) * math.cos(ang_rad)
            ty = cy - (radio + 22) * math.sin(ang_rad)
            etiqueta = "1G" if marca == 1000 else str(marca)
            self.create_text(
                tx,
                ty,
                text=etiqueta,
                fill=color_muted,
                font=(FONTS["family_mono"], 8),
            )

        # Aguja indicadora
        ang_aguja = math.radians(180.0 - extent_activo)
        nx = cx + (radio - 22) * math.cos(ang_aguja)
        ny = cy - (radio - 22) * math.sin(ang_aguja)
        self.create_line(
            cx,
            cy,
            nx,
            ny,
            fill=color_activo,
            width=3,
            capstyle=tk.ROUND,
        )
        # Centro de la aguja
        self.create_oval(
            cx - 6,
            cy - 6,
            cx + 6,
            cy + 6,
            fill=color_activo,
            outline=color_texto,
            width=1,
        )

        # Lectura digital central
        valor_str = f"{self._valor_actual:.0f}" if self._fase == "ping" else f"{self._valor_actual:.1f}"
        self.create_text(
            cx,
            cy - 44,
            text=valor_str,
            fill=color_texto,
            font=(FONTS["family_mono"], 24, "bold"),
        )
        self.create_text(
            cx,
            cy - 18,
            text=self._unidad,
            fill=color_activo,
            font=(FONTS["family_sans"], 11, "bold"),
        )
        # Subtexto de estado inferior
        self.create_text(
            cx,
            self._alto - 14,
            text=self._subtexto,
            fill=color_muted,
            font=(FONTS["family_sans"], 10),
        )


class GraficoComparativoCanvas(tk.Canvas):
    """Gráfico de barras horizontales Antes vs. Después para Descarga y Subida."""

    def __init__(self, master, width: int = 640, height: int = 128, **kwargs):
        super().__init__(
            master,
            width=width,
            height=height,
            highlightthickness=0,
            bd=0,
            **kwargs,
        )
        self._ancho = width
        self._alto = height
        self._comparativa: Optional[ComparativaVelocidad] = None
        self.refrescar_tema()

    def refrescar_tema(self) -> None:
        self.configure(bg=_resolver_color(COLORS["bg"]))
        self._dibujar()

    def actualizar(self, comparativa: ComparativaVelocidad) -> None:
        self._comparativa = comparativa
        self._dibujar()

    def _dibujar(self) -> None:
        self.delete("all")
        color_texto = _resolver_color(COLORS["text"])
        color_muted = _resolver_color(COLORS["text_muted"])
        color_pista = _resolver_color(COLORS["border"])

        es_oscuro = ctk.get_appearance_mode().lower() == "dark"
        color_antes = "#64748b" if es_oscuro else "#94a3b8"
        color_despues_down = "#3b82f6" if es_oscuro else "#2563eb"
        color_despues_up = "#34d399" if es_oscuro else "#047857"

        if not self._comparativa or not self._comparativa.esta_completa:
            self.create_text(
                self._ancho / 2,
                self._alto / 2,
                text="Completa las mediciones ANTES y DESPUÉS para ver la gráfica comparativa.",
                fill=color_muted,
                font=(FONTS["family_sans"], 11),
            )
            return

        antes = self._comparativa.antes
        despues = self._comparativa.despues

        # Leyenda superior derecha
        self.create_rectangle(self._ancho - 220, 8, self._ancho - 208, 18, fill=color_antes, outline="")
        self.create_text(self._ancho - 202, 13, text="Antes", fill=color_muted, anchor="w", font=(FONTS["family_sans"], 9))
        self.create_rectangle(self._ancho - 140, 8, self._ancho - 128, 18, fill=color_despues_down, outline="")
        self.create_text(self._ancho - 122, 13, text="Después (↓)", fill=color_muted, anchor="w", font=(FONTS["family_sans"], 9))
        self.create_rectangle(self._ancho - 50, 8, self._ancho - 38, 18, fill=color_despues_up, outline="")
        self.create_text(self._ancho - 32, 13, text="(↑)", fill=color_muted, anchor="w", font=(FONTS["family_sans"], 9))

        max_val = max(
            antes.descarga_mbps,
            despues.descarga_mbps,
            antes.subida_mbps,
            despues.subida_mbps,
            1.0,
        )

        x_label = 12
        x_bar = 100
        bar_max_w = self._ancho - x_bar - 105

        grupos = [
            ("Descarga", antes.descarga_mbps, despues.descarga_mbps, color_despues_down, 32),
            ("Subida", antes.subida_mbps, despues.subida_mbps, color_despues_up, 82),
        ]

        for titulo, val_antes, val_desp, col_desp, y_base in grupos:
            self.create_text(
                x_label,
                y_base + 14,
                text=titulo,
                fill=color_texto,
                anchor="w",
                font=(FONTS["family_sans"], 10, "bold"),
            )

            # Barra ANTES
            self.create_rectangle(x_bar, y_base, x_bar + bar_max_w, y_base + 13, fill=color_pista, outline="")
            w_antes = max(3, int((val_antes / max_val) * bar_max_w))
            self.create_rectangle(x_bar, y_base, x_bar + w_antes, y_base + 13, fill=color_antes, outline="")
            self.create_text(
                x_bar + bar_max_w + 8,
                y_base + 6,
                text=f"{val_antes:.1f} Mbps",
                fill=color_muted,
                anchor="w",
                font=(FONTS["family_mono"], 9),
            )

            # Barra DESPUÉS
            y2 = y_base + 18
            self.create_rectangle(x_bar, y2, x_bar + bar_max_w, y2 + 13, fill=color_pista, outline="")
            w_desp = max(3, int((val_desp / max_val) * bar_max_w))
            self.create_rectangle(x_bar, y2, x_bar + w_desp, y2 + 13, fill=col_desp, outline="")
            self.create_text(
                x_bar + bar_max_w + 8,
                y2 + 6,
                text=f"{val_desp:.1f} Mbps",
                fill=color_texto,
                anchor="w",
                font=(FONTS["family_mono"], 9, "bold"),
            )


class SpeedTestModal(ctk.CTkToplevel):
    """
    Ventana modal emergente para diagnosticar la velocidad de Internet
    Antes y Después de aislar dispositivos en RedLocalBlock.
    """

    def __init__(
        self,
        master,
        speedtest_service: SpeedTestService,
        comparativa: ComparativaVelocidad,
        obtener_aislados_fn: Callable[[], int],
        on_cerrar: Optional[Callable[[], None]] = None,
    ):
        super().__init__(master)

        self.speedtest_service = speedtest_service
        self.comparativa = comparativa
        self.obtener_aislados_fn = obtener_aislados_fn
        self._on_cerrar_callback = on_cerrar
        self._ranura_activa: Optional[str] = None  # "antes" o "despues"

        self.title("⚡ Test de Velocidad (Antes / Después) - RedLocalBlock")
        self.geometry("760x710")
        self.minsize(700, 620)
        self.configure(fg_color=COLORS["surface"])
        self.transient(master)

        self.protocol("WM_DELETE_WINDOW", self._al_cerrar)

        self._construir_ui()
        self._actualizar_tarjetas()

    def _construir_ui(self) -> None:
        # 1. Cabecera
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=SPACING["lg"], pady=(SPACING["md"], SPACING["xs"]))

        ctk.CTkLabel(
            header,
            text="⚡ Test de Velocidad Integrado (Antes / Después)",
            font=(FONTS["family_sans"], FONTS["sizes"]["lg"], "bold"),
            text_color=COLORS["text"],
        ).pack(anchor="w")

        ctk.CTkLabel(
            header,
            text="🔒 Bajo demanda a Cloudflare Edge · Solo en memoria de sesión (DSGVO) · Sin telemetría",
            font=(FONTS["family_sans"], FONTS["sizes"]["xs"]),
            text_color=COLORS["text_muted"],
        ).pack(anchor="w", pady=(2, 0))

        # 2. Contenedor scrollable principal para adaptarse a cualquier resolución
        scroll = ctk.CTkScrollableFrame(
            self,
            fg_color="transparent",
            scrollbar_button_color=COLORS["border"],
            scrollbar_button_hover_color=COLORS["accent"],
        )
        scroll.pack(fill="both", expand=True, padx=SPACING["md"], pady=SPACING["xs"])

        # 2a. Sección de Velocímetro Dinámico
        gauge_card = ctk.CTkFrame(
            scroll,
            fg_color=COLORS["surface"],
            corner_radius=RADII["lg"],
            border_width=1,
            border_color=COLORS["border"],
        )
        gauge_card.pack(fill="x", padx=SPACING["xs"], pady=(0, SPACING["sm"]))

        self.velocimetro = VelocimetroCanvas(gauge_card, width=340, height=195)
        self.velocimetro.pack(pady=(SPACING["sm"], 2))

        progreso_row = ctk.CTkFrame(gauge_card, fg_color="transparent")
        progreso_row.pack(fill="x", padx=SPACING["lg"], pady=(2, SPACING["md"]))

        self.progress_bar = ctk.CTkProgressBar(
            progreso_row,
            height=8,
            progress_color=COLORS["accent"],
            fg_color=COLORS["border"],
        )
        self.progress_bar.set(0)
        self.progress_bar.pack(side="left", fill="x", expand=True, padx=(0, SPACING["sm"]))

        self.btn_cancelar = ctk.CTkButton(
            progreso_row,
            text="✕ Cancelar",
            width=90,
            height=28,
            font=(FONTS["family_sans"], FONTS["sizes"]["xs"], "bold"),
            fg_color=COLORS["danger"],
            hover_color=COLORS["danger_hover"],
            text_color=COLORS["on_danger"],
            corner_radius=RADII["sm"],
            state="disabled",
            command=self._cancelar_prueba,
        )
        self.btn_cancelar.pack(side="right")

        # 2b. Tarjetas comparativas (ANTES vs DESPUÉS)
        cards_row = ctk.CTkFrame(scroll, fg_color="transparent")
        cards_row.pack(fill="x", padx=SPACING["xs"], pady=SPACING["xs"])
        cards_row.grid_columnconfigure(0, weight=1, uniform="col")
        cards_row.grid_columnconfigure(1, weight=1, uniform="col")

        self.card_antes = self._crear_tarjeta_medicion(
            cards_row,
            titulo="1. ANTES (Línea Base)",
            texto_boton="▶ Medir ANTES",
            color_boton=COLORS["accent"],
            hover_boton=COLORS["accent_hover"],
            comando=lambda: self._iniciar_medicion("antes"),
        )
        self.card_antes["frame"].grid(row=0, column=0, sticky="nsew", padx=(0, SPACING["xs"]))

        self.card_despues = self._crear_tarjeta_medicion(
            cards_row,
            titulo="2. DESPUÉS (Post-Aislamiento)",
            texto_boton="▶ Medir DESPUÉS",
            color_boton=COLORS["success"],
            hover_boton=COLORS["success_hover"],
            comando=lambda: self._iniciar_medicion("despues"),
        )
        self.card_despues["frame"].grid(row=0, column=1, sticky="nsew", padx=(SPACING["xs"], 0))

        # 2c. Gráfico Comparativo de Barras
        chart_card = ctk.CTkFrame(
            scroll,
            fg_color=COLORS["bg"],
            corner_radius=RADII["md"],
            border_width=1,
            border_color=COLORS["border"],
        )
        chart_card.pack(fill="x", padx=SPACING["xs"], pady=SPACING["sm"])

        self.grafico_barras = GraficoComparativoCanvas(chart_card, width=640, height=128)
        self.grafico_barras.pack(pady=SPACING["xs"], padx=SPACING["xs"])

        # 2d. Banner de Veredicto
        self.banner_veredicto = ctk.CTkFrame(
            scroll,
            fg_color=COLORS["bg"],
            corner_radius=RADII["md"],
            border_width=1,
            border_color=COLORS["border"],
        )
        self.banner_veredicto.pack(fill="x", padx=SPACING["xs"], pady=(0, SPACING["xs"]))

        self.lbl_veredicto = ctk.CTkLabel(
            self.banner_veredicto,
            text="",
            font=(FONTS["family_sans"], FONTS["sizes"]["sm"], "bold"),
            text_color=COLORS["text"],
            wraplength=640,
            justify="left",
        )
        self.lbl_veredicto.pack(anchor="w", padx=SPACING["md"], pady=SPACING["sm"])

        # 3. Barra inferior de acciones
        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(fill="x", padx=SPACING["lg"], pady=(SPACING["xs"], SPACING["md"]))

        self.btn_reiniciar = ctk.CTkButton(
            footer,
            text="🔄 Nueva Comparativa",
            font=(FONTS["family_sans"], FONTS["sizes"]["xs"], "bold"),
            fg_color=COLORS["bg"],
            hover_color=COLORS["surface_hover"],
            text_color=COLORS["text"],
            border_width=1,
            border_color=COLORS["border"],
            corner_radius=RADII["md"],
            height=34,
            command=self._reiniciar_comparativa,
        )
        self.btn_reiniciar.pack(side="left")

        ctk.CTkButton(
            footer,
            text="Cerrar",
            font=(FONTS["family_sans"], FONTS["sizes"]["xs"], "bold"),
            fg_color=COLORS["accent"],
            hover_color=COLORS["accent_hover"],
            text_color=COLORS["on_accent"],
            corner_radius=RADII["md"],
            width=100,
            height=34,
            command=self._al_cerrar,
        ).pack(side="right")

    def _crear_tarjeta_medicion(
        self,
        master,
        titulo: str,
        texto_boton: str,
        color_boton,
        hover_boton,
        comando: Callable[[], None],
    ) -> dict:
        frame = ctk.CTkFrame(
            master,
            fg_color=COLORS["bg"],
            corner_radius=RADII["md"],
            border_width=1,
            border_color=COLORS["border"],
        )

        ctk.CTkLabel(
            frame,
            text=titulo,
            font=(FONTS["family_sans"], FONTS["sizes"]["sm"], "bold"),
            text_color=COLORS["text"],
        ).pack(anchor="w", padx=SPACING["md"], pady=(SPACING["sm"], SPACING["xs"]))

        lbl_meta = ctk.CTkLabel(
            frame,
            text="Sin medición registrada",
            font=(FONTS["family_sans"], FONTS["sizes"]["xs"]),
            text_color=COLORS["text_muted"],
        )
        lbl_meta.pack(anchor="w", padx=SPACING["md"], pady=(0, SPACING["xs"]))

        lbl_down = ctk.CTkLabel(
            frame,
            text="↓ Descarga:  -- Mbps",
            font=(FONTS["family_mono"], FONTS["sizes"]["sm"], "bold"),
            text_color=COLORS["text"],
        )
        lbl_down.pack(anchor="w", padx=SPACING["md"], pady=1)

        lbl_up = ctk.CTkLabel(
            frame,
            text="↑ Subida:    -- Mbps",
            font=(FONTS["family_mono"], FONTS["sizes"]["sm"]),
            text_color=COLORS["text"],
        )
        lbl_up.pack(anchor="w", padx=SPACING["md"], pady=1)

        lbl_ping = ctk.CTkLabel(
            frame,
            text="⏱ Ping:      -- ms",
            font=(FONTS["family_mono"], FONTS["sizes"]["xs"]),
            text_color=COLORS["text_muted"],
        )
        lbl_ping.pack(anchor="w", padx=SPACING["md"], pady=(1, SPACING["sm"]))

        btn = ctk.CTkButton(
            frame,
            text=texto_boton,
            font=(FONTS["family_sans"], FONTS["sizes"]["xs"], "bold"),
            fg_color=color_boton,
            hover_color=hover_boton,
            text_color=COLORS["on_accent"],
            corner_radius=RADII["md"],
            height=34,
            command=comando,
        )
        btn.pack(fill="x", padx=SPACING["md"], pady=(0, SPACING["md"]))

        return {
            "frame": frame,
            "lbl_meta": lbl_meta,
            "lbl_down": lbl_down,
            "lbl_up": lbl_up,
            "lbl_ping": lbl_ping,
            "btn": btn,
        }

    def _iniciar_medicion(self, ranura: str) -> None:
        if self.speedtest_service.esta_en_ejecucion:
            return

        self._ranura_activa = ranura
        self._set_controles_ejecucion(True)
        self.progress_bar.set(0.02)
        self.velocimetro.set_estado("ping", 0.0, f"Iniciando medición {ranura.upper()}...")

        aislados = self.obtener_aislados_fn()

        def on_progreso(progreso: float, fase: str, valor: float, etiqueta: str):
            self._safe_after(lambda: self._actualizar_progreso_ui(progreso, fase, valor, etiqueta))

        def on_completado(resultado: ResultadoVelocidad):
            def _aplicar():
                if ranura == "antes":
                    self.comparativa.antes = resultado
                else:
                    self.comparativa.despues = resultado
                self._set_controles_ejecucion(False)
                self.progress_bar.set(1.0)
                self.velocimetro.set_estado(
                    "done",
                    resultado.descarga_mbps,
                    f"{ranura.upper()} listo · {resultado.descarga_mbps:.1f} Mbps ↓ / {resultado.subida_mbps:.1f} Mbps ↑",
                )
                self._actualizar_tarjetas()
            self._safe_after(_aplicar)

        def on_error(mensaje: str):
            def _mostrar_error():
                self._set_controles_ejecucion(False)
                self.progress_bar.set(0)
                self.velocimetro.set_estado("idle", 0.0, "Error de conexión")
                self.lbl_veredicto.configure(text=f"❌ {mensaje}", text_color=COLORS["danger"])
            self._safe_after(_mostrar_error)

        def on_cancelado():
            def _mostrar_cancelado():
                self._set_controles_ejecucion(False)
                self.progress_bar.set(0)
                self.velocimetro.set_estado("idle", 0.0, "Prueba cancelada")
            self._safe_after(_mostrar_cancelado)

        iniciado = self.speedtest_service.iniciar_prueba_asincrona(
            dispositivos_aislados=aislados,
            on_progreso=on_progreso,
            on_completado=on_completado,
            on_error=on_error,
            on_cancelado=on_cancelado,
        )
        if not iniciado:
            self._set_controles_ejecucion(False)

    def _safe_after(self, fn: Callable[[], None]) -> None:
        """Ejecuta fn en el hilo de Tkinter solo si el modal aún existe."""
        try:
            if self.winfo_exists():
                self.after(0, fn)
        except Exception:
            pass

    def _actualizar_progreso_ui(self, progreso: float, fase: str, valor: float, etiqueta: str) -> None:
        if not self.winfo_exists():
            return
        self.progress_bar.set(progreso)
        self.velocimetro.set_estado(fase, valor, etiqueta)

    def _cancelar_prueba(self) -> None:
        self.speedtest_service.cancelar()
        self.btn_cancelar.configure(state="disabled")

    def _reiniciar_comparativa(self) -> None:
        if self.speedtest_service.esta_en_ejecucion:
            return
        self.comparativa.reiniciar()
        self.progress_bar.set(0)
        self.velocimetro.reiniciar()
        self._actualizar_tarjetas()

    def _set_controles_ejecucion(self, ejecutando: bool) -> None:
        estado_btns = "disabled" if ejecutando else "normal"
        self.card_antes["btn"].configure(state=estado_btns)
        self.card_despues["btn"].configure(state=estado_btns)
        self.btn_reiniciar.configure(state=estado_btns)
        self.btn_cancelar.configure(state="normal" if ejecutando else "disabled")

    def _actualizar_tarjetas(self) -> None:
        self._rellenar_tarjeta(self.card_antes, self.comparativa.antes, mostrar_deltas=False)
        self._rellenar_tarjeta(self.card_despues, self.comparativa.despues, mostrar_deltas=self.comparativa.esta_completa)
        self.grafico_barras.actualizar(self.comparativa)

        nivel, mensaje = self.comparativa.resumen_veredicto()
        color_borde = COLORS["border"]
        color_texto = COLORS["text"]
        if nivel == "mejora":
            color_borde = COLORS["success"]
            color_texto = COLORS["log_success"]
        elif nivel == "empeora":
            color_borde = COLORS["warning"]
            color_texto = COLORS["log_warn"]

        self.banner_veredicto.configure(border_color=color_borde)
        self.lbl_veredicto.configure(text=mensaje, text_color=color_texto)

    def _rellenar_tarjeta(self, card: dict, res: Optional[ResultadoVelocidad], mostrar_deltas: bool) -> None:
        if res is None:
            card["lbl_meta"].configure(text="Sin medición registrada")
            card["lbl_down"].configure(text="↓ Descarga:  -- Mbps")
            card["lbl_up"].configure(text="↑ Subida:    -- Mbps")
            card["lbl_ping"].configure(text="⏱ Ping:      -- ms")
            return

        card["lbl_meta"].configure(
            text=f"Hora: {res.hora_formateada} · Aislados: {res.dispositivos_aislados}"
        )

        down_txt = f"↓ Descarga:  {res.descarga_mbps:.2f} Mbps"
        up_txt = f"↑ Subida:    {res.subida_mbps:.2f} Mbps"
        ping_txt = f"⏱ Ping:      {res.ping_ms:.1f} ms (Jitter {res.jitter_ms:.1f} ms)"

        if mostrar_deltas:
            pct_d = self.comparativa.delta_descarga_pct
            pct_u = self.comparativa.delta_subida_pct
            d_ping = self.comparativa.delta_ping_ms
            if pct_d is not None:
                flecha = "▲" if pct_d >= 0 else "▼"
                down_txt += f"  ({pct_d:+.1f}% {flecha})"
            if pct_u is not None:
                flecha_u = "▲" if pct_u >= 0 else "▼"
                up_txt += f"  ({pct_u:+.1f}% {flecha_u})"
            if d_ping is not None:
                ping_txt += f"  ({d_ping:+.1f} ms)"

        card["lbl_down"].configure(text=down_txt)
        card["lbl_up"].configure(text=up_txt)
        card["lbl_ping"].configure(text=ping_txt)

    def refrescar_tema(self) -> None:
        """Sincroniza los colores de ambos tk.Canvas cuando el usuario alterna Dark/Light Mode."""
        if self.winfo_exists():
            self.velocimetro.refrescar_tema()
            self.grafico_barras.refrescar_tema()

    def _al_cerrar(self) -> None:
        if self.speedtest_service.esta_en_ejecucion:
            self.speedtest_service.cancelar()
        self.velocimetro.detener_animacion()
        if self._on_cerrar_callback:
            self._on_cerrar_callback()
        self.destroy()
