"""
Servicio asíncrono de medición de velocidad de Internet (Ping, Jitter, Descarga y Subida).
Utiliza exclusivamente la biblioteca estándar de Python (urllib) contra Cloudflare Edge
para mantener 0 dependencias externas y compatibilidad total con PyInstaller.
"""

import ssl
import statistics
import threading
import time
import urllib.error
import urllib.request
from typing import Callable, List, Optional, Tuple

from src.models.speedtest_result import ResultadoVelocidad
from src.utils.logger import AppLogger


class SpeedTestCancelledError(Exception):
    """Excepción interna lanzada cuando el usuario cancela la prueba en curso."""


class SpeedTestService:
    """
    Ejecuta pruebas de velocidad bajo demanda en un hilo secundario,
    reportando métricas instantáneas para alimentar el velocímetro en vivo.
    """

    URL_DOWN_BASE = "https://speed.cloudflare.com/__down"
    URL_UP_BASE = "https://speed.cloudflare.com/__up"
    USER_AGENT = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )

    PING_MUESTRAS = 5
    DOWN_BYTES_OBJETIVO = 15_000_000  # 15 MB máx.
    DOWN_MAX_SEGUNDOS = 4.5
    DOWN_CHUNK_SIZE = 65_536  # 64 KB

    UP_RAFAGA_BYTES = 524_288  # 512 KB por ráfaga para feedback en vivo y cancelación rápida
    UP_MAX_RAFAGAS = 8
    UP_MAX_SEGUNDOS = 4.0

    HTTP_TIMEOUT = 10.0

    def __init__(self, logger: Optional[AppLogger] = None):
        self.logger = logger
        self._lock = threading.Lock()
        self._en_ejecucion = False
        self._cancel_event = threading.Event()
        self._ssl_context = ssl.create_default_context()

    @property
    def esta_en_ejecucion(self) -> bool:
        with self._lock:
            return self._en_ejecucion

    def cancelar(self) -> None:
        """Solicita la cancelación cooperativa de la prueba en curso."""
        self._cancel_event.set()

    def iniciar_prueba_asincrona(
        self,
        dispositivos_aislados: int = 0,
        on_progreso: Optional[Callable[[float, str, float, str], None]] = None,
        on_completado: Optional[Callable[[ResultadoVelocidad], None]] = None,
        on_error: Optional[Callable[[str], None]] = None,
        on_cancelado: Optional[Callable[[], None]] = None,
    ) -> bool:
        """
        Lanza la medición completa en segundo plano.
        Retorna False si ya existe una prueba ejecutándose.
        """
        with self._lock:
            if self._en_ejecucion:
                return False
            self._en_ejecucion = True
            self._cancel_event.clear()

        hilo = threading.Thread(
            target=self._ejecutar_flujo,
            args=(dispositivos_aislados, on_progreso, on_completado, on_error, on_cancelado),
            daemon=True,
            name="SpeedTestWorker",
        )
        hilo.start()
        return True

    def _verificar_cancelacion(self) -> None:
        if self._cancel_event.is_set():
            raise SpeedTestCancelledError("Prueba cancelada por el usuario.")

    def _emitir_progreso(
        self,
        callback: Optional[Callable[[float, str, float, str], None]],
        progreso: float,
        fase: str,
        valor_actual: float,
        etiqueta: str,
    ) -> None:
        if callback:
            try:
                callback(max(0.0, min(1.0, progreso)), fase, max(0.0, valor_actual), etiqueta)
            except Exception:
                pass

    def _ejecutar_flujo(
        self,
        dispositivos_aislados: int,
        on_progreso: Optional[Callable[[float, str, float, str], None]],
        on_completado: Optional[Callable[[ResultadoVelocidad], None]],
        on_error: Optional[Callable[[str], None]],
        on_cancelado: Optional[Callable[[], None]],
    ) -> None:
        try:
            if self.logger:
                self.logger.info("Iniciando test de velocidad bajo demanda (Cloudflare Edge)...")

            # 1. Ping y Jitter (0% -> 20%)
            ping_ms, jitter_ms = self._medir_ping(on_progreso)

            # 2. Descarga (20% -> 65%)
            descarga_mbps = self._medir_descarga(on_progreso)

            # 3. Subida (65% -> 100%)
            subida_mbps = self._medir_subida(on_progreso)

            resultado = ResultadoVelocidad(
                ping_ms=round(ping_ms, 1),
                jitter_ms=round(jitter_ms, 1),
                descarga_mbps=round(descarga_mbps, 2),
                subida_mbps=round(subida_mbps, 2),
                dispositivos_aislados=dispositivos_aislados,
                servidor="Cloudflare Edge",
            )

            self._emitir_progreso(
                on_progreso,
                1.0,
                "done",
                resultado.descarga_mbps,
                f"Completado: {resultado.descarga_mbps:.1f} Mbps ↓ / {resultado.subida_mbps:.1f} Mbps ↑",
            )

            if self.logger:
                self.logger.info(
                    f"Test de velocidad finalizado: Ping {resultado.ping_ms:.1f} ms | "
                    f"Descarga {resultado.descarga_mbps:.2f} Mbps | Subida {resultado.subida_mbps:.2f} Mbps"
                )

            if on_completado:
                on_completado(resultado)

        except SpeedTestCancelledError:
            if self.logger:
                self.logger.warn("Test de velocidad cancelado por el usuario.")
            if on_cancelado:
                on_cancelado()

        except urllib.error.URLError as exc:
            msg = f"Sin conexión o servidor inalcanzable: {exc.reason}"
            if self.logger:
                self.logger.error(f"Error en test de velocidad: {msg}")
            if on_error:
                on_error(msg)

        except TimeoutError:
            msg = "Tiempo de espera agotado al conectar con el servidor de pruebas."
            if self.logger:
                self.logger.error(f"Error en test de velocidad: {msg}")
            if on_error:
                on_error(msg)

        except Exception as exc:
            msg = f"Error inesperado en el test de velocidad: {exc}"
            if self.logger:
                self.logger.error(msg)
            if on_error:
                on_error(msg)

        finally:
            with self._lock:
                self._en_ejecucion = False

    def _headers_base(self, extra: Optional[dict] = None) -> dict:
        headers = {
            "User-Agent": self.USER_AGENT,
            "Referer": "https://speed.cloudflare.com/",
            "Origin": "https://speed.cloudflare.com",
            "Accept": "*/*",
            "Cache-Control": "no-cache",
        }
        if extra:
            headers.update(extra)
        return headers

    def _medir_ping(
        self, on_progreso: Optional[Callable[[float, str, float, str], None]]
    ) -> Tuple[float, float]:
        """Realiza PING_MUESTRAS peticiones ligeras para estimar latencia mediana y jitter."""
        muestras_ms: List[float] = []

        for i in range(self.PING_MUESTRAS):
            self._verificar_cancelacion()
            url = f"{self.URL_DOWN_BASE}?bytes=0&t={time.time_ns()}"
            req = urllib.request.Request(
                url,
                headers=self._headers_base(),
                method="GET",
            )

            t0 = time.perf_counter()
            with urllib.request.urlopen(req, timeout=self.HTTP_TIMEOUT, context=self._ssl_context) as resp:
                resp.read()
            rtt_ms = (time.perf_counter() - t0) * 1000.0
            muestras_ms.append(rtt_ms)

            progreso = ((i + 1) / self.PING_MUESTRAS) * 0.20
            self._emitir_progreso(
                on_progreso,
                progreso,
                "ping",
                rtt_ms,
                f"Midiendo latencia ({i + 1}/{self.PING_MUESTRAS}) · {rtt_ms:.0f} ms",
            )

        # Descartar el primer handshake TLS frío si tenemos suficientes muestras
        validas = muestras_ms[1:] if len(muestras_ms) >= 3 else muestras_ms
        ping_mediana = statistics.median(validas)

        if len(validas) >= 2:
            diffs = [abs(validas[idx] - validas[idx - 1]) for idx in range(1, len(validas))]
            jitter = statistics.mean(diffs)
        else:
            jitter = 0.0

        return ping_mediana, jitter

    def _medir_descarga(
        self, on_progreso: Optional[Callable[[float, str, float, str], None]]
    ) -> float:
        """Descarga datos en streaming midiendo throughput real en Mbps."""
        self._verificar_cancelacion()
        url = f"{self.URL_DOWN_BASE}?bytes={self.DOWN_BYTES_OBJETIVO}&t={time.time_ns()}"
        req = urllib.request.Request(
            url,
            headers=self._headers_base(),
            method="GET",
        )

        self._emitir_progreso(on_progreso, 0.22, "download", 0.0, "Iniciando prueba de descarga...")

        total_bytes = 0
        t_inicio = time.perf_counter()
        t_ultimo_reporte = t_inicio

        with urllib.request.urlopen(req, timeout=self.HTTP_TIMEOUT, context=self._ssl_context) as resp:
            while True:
                self._verificar_cancelacion()
                chunk = resp.read(self.DOWN_CHUNK_SIZE)
                if not chunk:
                    break

                total_bytes += len(chunk)
                ahora = time.perf_counter()
                transcurrido = ahora - t_inicio

                if (ahora - t_ultimo_reporte) >= 0.10 and transcurrido > 0.05:
                    mbps_actual = (total_bytes * 8.0) / (transcurrido * 1_000_000.0)
                    avance_bytes = total_bytes / self.DOWN_BYTES_OBJETIVO
                    avance_tiempo = transcurrido / self.DOWN_MAX_SEGUNDOS
                    avance_fase = min(1.0, max(avance_bytes, avance_tiempo))
                    progreso_total = 0.20 + avance_fase * 0.45

                    self._emitir_progreso(
                        on_progreso,
                        progreso_total,
                        "download",
                        mbps_actual,
                        f"Probando descarga · {mbps_actual:.1f} Mbps",
                    )
                    t_ultimo_reporte = ahora

                if transcurrido >= self.DOWN_MAX_SEGUNDOS:
                    break

        duracion = max(0.001, time.perf_counter() - t_inicio)
        return (total_bytes * 8.0) / (duracion * 1_000_000.0)

    def _medir_subida(
        self, on_progreso: Optional[Callable[[float, str, float, str], None]]
    ) -> float:
        """Envía ráfagas en memoria para medir velocidad de subida en Mbps con cancelación rápida."""
        self._verificar_cancelacion()
        self._emitir_progreso(on_progreso, 0.66, "upload", 0.0, "Iniciando prueba de subida...")

        payload = b"\x00" * self.UP_RAFAGA_BYTES
        total_bytes = 0
        tiempo_envio_acumulado = 0.0
        t_fase_inicio = time.perf_counter()

        for i in range(self.UP_MAX_RAFAGAS):
            self._verificar_cancelacion()
            url = f"{self.URL_UP_BASE}?t={time.time_ns()}"
            req = urllib.request.Request(
                url,
                data=payload,
                headers=self._headers_base({"Content-Type": "application/octet-stream"}),
                method="POST",
            )

            t0 = time.perf_counter()
            with urllib.request.urlopen(req, timeout=self.HTTP_TIMEOUT, context=self._ssl_context) as resp:
                resp.read()
            dt = max(0.001, time.perf_counter() - t0)

            total_bytes += len(payload)
            tiempo_envio_acumulado += dt
            mbps_actual = (total_bytes * 8.0) / (tiempo_envio_acumulado * 1_000_000.0)

            transcurrido_fase = time.perf_counter() - t_fase_inicio
            avance_rafagas = (i + 1) / self.UP_MAX_RAFAGAS
            avance_tiempo = transcurrido_fase / self.UP_MAX_SEGUNDOS
            avance_fase = min(1.0, max(avance_rafagas, avance_tiempo))
            progreso_total = 0.65 + avance_fase * 0.35

            self._emitir_progreso(
                on_progreso,
                progreso_total,
                "upload",
                mbps_actual,
                f"Probando subida · {mbps_actual:.1f} Mbps",
            )

            if transcurrido_fase >= self.UP_MAX_SEGUNDOS:
                break

        if tiempo_envio_acumulado <= 0:
            return 0.0
        return (total_bytes * 8.0) / (tiempo_envio_acumulado * 1_000_000.0)
