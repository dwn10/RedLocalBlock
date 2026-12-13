"""
Modelos de dominio para el Test de Velocidad Integrado (Antes / Después).
Almacenamiento estrictamente en memoria de sesión (DSGVO / Local-First).
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, Tuple


@dataclass
class ResultadoVelocidad:
    """Instantánea de una medición individual de velocidad de Internet."""

    ping_ms: float
    jitter_ms: float
    descarga_mbps: float
    subida_mbps: float
    dispositivos_aislados: int = 0
    servidor: str = "Cloudflare Edge"
    timestamp: datetime = field(default_factory=datetime.now)

    @property
    def hora_formateada(self) -> str:
        """Devuelve la hora de la medición en formato HH:MM:SS."""
        return self.timestamp.strftime("%H:%M:%S")


@dataclass
class ComparativaVelocidad:
    """
    Contenedor de sesión para comparar una medición ANTES (línea base)
    contra una medición DESPUÉS (post-aislamiento).
    """

    antes: Optional[ResultadoVelocidad] = None
    despues: Optional[ResultadoVelocidad] = None

    @property
    def esta_completa(self) -> bool:
        """Indica si ambas mediciones (Antes y Después) están presentes."""
        return self.antes is not None and self.despues is not None

    @staticmethod
    def _calcular_pct(base: float, nuevo: float) -> Optional[float]:
        if base <= 0:
            return None
        return round(((nuevo - base) / base) * 100.0, 1)

    @property
    def delta_descarga_mbps(self) -> Optional[float]:
        if not self.esta_completa:
            return None
        return round(self.despues.descarga_mbps - self.antes.descarga_mbps, 2)

    @property
    def delta_descarga_pct(self) -> Optional[float]:
        if not self.esta_completa:
            return None
        return self._calcular_pct(self.antes.descarga_mbps, self.despues.descarga_mbps)

    @property
    def delta_subida_mbps(self) -> Optional[float]:
        if not self.esta_completa:
            return None
        return round(self.despues.subida_mbps - self.antes.subida_mbps, 2)

    @property
    def delta_subida_pct(self) -> Optional[float]:
        if not self.esta_completa:
            return None
        return self._calcular_pct(self.antes.subida_mbps, self.despues.subida_mbps)

    @property
    def delta_ping_ms(self) -> Optional[float]:
        """Delta de latencia en ms (un valor negativo indica mejora)."""
        if not self.esta_completa:
            return None
        return round(self.despues.ping_ms - self.antes.ping_ms, 1)

    @property
    def delta_ping_pct(self) -> Optional[float]:
        if not self.esta_completa:
            return None
        return self._calcular_pct(self.antes.ping_ms, self.despues.ping_ms)

    def resumen_veredicto(self) -> Tuple[str, str]:
        """
        Genera un veredicto legible para el usuario.
        Retorna (nivel, mensaje) donde nivel es 'mejora', 'empeora' o 'neutro'.
        """
        if not self.esta_completa:
            return (
                "neutro",
                "Realiza la medición ANTES y luego DESPUÉS de aislar un dispositivo para ver el impacto real.",
            )

        d_down = self.delta_descarga_mbps or 0.0
        pct_down = self.delta_descarga_pct
        d_ping = self.delta_ping_ms or 0.0
        aislados = self.despues.dispositivos_aislados

        contexto_aislados = (
            f" con {aislados} dispositivo{'s' if aislados != 1 else ''} aislado{'s' if aislados != 1 else ''}"
            if aislados > 0
            else ""
        )

        pct_txt = f" ({pct_down:+.1f}%)" if pct_down is not None else ""

        if d_down >= 2.0 or (pct_down is not None and pct_down >= 5.0):
            return (
                "mejora",
                f"✅ Tu descarga mejoró en {d_down:+.2f} Mbps{pct_txt}{contexto_aislados}.",
            )

        if d_down <= -2.0 and (pct_down is not None and pct_down <= -5.0):
            return (
                "empeora",
                f"⚠️ Tu descarga bajó en {d_down:.2f} Mbps{pct_txt}{contexto_aislados}. Puede haber congestión externa.",
            )

        if d_ping <= -5.0:
            return (
                "mejora",
                f"✅ La latencia (Ping) mejoró en {d_ping:.1f} ms{contexto_aislados} (velocidad estable).",
            )

        return (
            "neutro",
            f"ℹ️ Sin cambios significativos ({d_down:+.2f} Mbps{pct_txt}){contexto_aislados}.",
        )

    def reiniciar(self) -> None:
        """Limpia las mediciones de la sesión actual."""
        self.antes = None
        self.despues = None
