"""
Pruebas unitarias offline para los modelos, servicio y escala gráfica
del Test de Velocidad Integrado (Antes / Después).
"""

import threading
import time
import unittest
import urllib.error
from unittest.mock import MagicMock, patch

from src.models.speedtest_result import ComparativaVelocidad, ResultadoVelocidad
from src.services.speedtest_service import SpeedTestService
from src.ui.components.speedtest_modal import _velocidad_a_fraccion


class _FakeHTTPResponse:
    """Respuesta HTTP simulada compatible con context manager para pruebas offline."""

    def __init__(self, payload: bytes = b"", chunk_delay: float = 0.0):
        self._payload = payload
        self._offset = 0
        self._chunk_delay = chunk_delay

    def read(self, size: int = -1) -> bytes:
        if self._chunk_delay > 0:
            time.sleep(self._chunk_delay)
        if size is None or size < 0:
            data = self._payload[self._offset:]
            self._offset = len(self._payload)
            return data
        if self._offset >= len(self._payload):
            return b""
        data = self._payload[self._offset:self._offset + size]
        self._offset += len(data)
        return data

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False


class TestComparativaVelocidad(unittest.TestCase):

    def test_incompleta_retorna_none_en_deltas(self):
        comp = ComparativaVelocidad()
        self.assertFalse(comp.esta_completa)
        self.assertIsNone(comp.delta_descarga_mbps)
        self.assertIsNone(comp.delta_descarga_pct)
        nivel, _ = comp.resumen_veredicto()
        self.assertEqual(nivel, "neutro")

    def test_calculo_deltas_y_veredicto_mejora(self):
        antes = ResultadoVelocidad(ping_ms=40.0, jitter_ms=5.0, descarga_mbps=50.0, subida_mbps=20.0, dispositivos_aislados=0)
        despues = ResultadoVelocidad(ping_ms=22.0, jitter_ms=2.0, descarga_mbps=90.0, subida_mbps=30.0, dispositivos_aislados=2)
        comp = ComparativaVelocidad(antes=antes, despues=despues)

        self.assertTrue(comp.esta_completa)
        self.assertEqual(comp.delta_descarga_mbps, 40.0)
        self.assertEqual(comp.delta_descarga_pct, 80.0)
        self.assertEqual(comp.delta_subida_mbps, 10.0)
        self.assertEqual(comp.delta_subida_pct, 50.0)
        self.assertEqual(comp.delta_ping_ms, -18.0)

        nivel, msg = comp.resumen_veredicto()
        self.assertEqual(nivel, "mejora")
        self.assertIn("+40.00 Mbps", msg)
        self.assertIn("2 dispositivos aislados", msg)

    def test_veredicto_empeora_y_division_por_cero(self):
        antes = ResultadoVelocidad(ping_ms=20.0, jitter_ms=1.0, descarga_mbps=100.0, subida_mbps=20.0)
        despues = ResultadoVelocidad(ping_ms=30.0, jitter_ms=3.0, descarga_mbps=70.0, subida_mbps=15.0)
        comp = ComparativaVelocidad(antes=antes, despues=despues)
        nivel, _ = comp.resumen_veredicto()
        self.assertEqual(nivel, "empeora")

        # Protección ante base 0
        comp_cero = ComparativaVelocidad(
            antes=ResultadoVelocidad(ping_ms=0.0, jitter_ms=0.0, descarga_mbps=0.0, subida_mbps=0.0),
            despues=ResultadoVelocidad(ping_ms=15.0, jitter_ms=1.0, descarga_mbps=25.0, subida_mbps=10.0),
        )
        self.assertIsNone(comp_cero.delta_descarga_pct)
        self.assertIsNone(comp_cero.delta_ping_pct)

    def test_reiniciar_limpia_mediciones(self):
        res = ResultadoVelocidad(ping_ms=15.0, jitter_ms=1.0, descarga_mbps=100.0, subida_mbps=50.0)
        comp = ComparativaVelocidad(antes=res, despues=res)
        comp.reiniciar()
        self.assertFalse(comp.esta_completa)
        self.assertIsNone(comp.antes)
        self.assertIsNone(comp.despues)

    def test_escala_velocimetro_monotona_y_acotada(self):
        self.assertEqual(_velocidad_a_fraccion(0.0), 0.0)
        self.assertEqual(_velocidad_a_fraccion(-5.0), 0.0)
        self.assertAlmostEqual(_velocidad_a_fraccion(1000.0), 1.0, places=5)
        self.assertEqual(_velocidad_a_fraccion(5000.0), 1.0)
        self.assertLess(_velocidad_a_fraccion(25.0), _velocidad_a_fraccion(100.0))
        self.assertLess(_velocidad_a_fraccion(100.0), _velocidad_a_fraccion(500.0))


class TestSpeedTestService(unittest.TestCase):

    @patch("src.services.speedtest_service.urllib.request.urlopen")
    def test_flujo_completo_asincrono_exitoso(self, mock_urlopen):
        def fake_urlopen(req, timeout=10.0, context=None):
            if "__down?bytes=0" in req.full_url:
                return _FakeHTTPResponse(b"", chunk_delay=0.002)
            if "__down?bytes=" in req.full_url:
                return _FakeHTTPResponse(b"x" * 262_144, chunk_delay=0.002)
            return _FakeHTTPResponse(b"ok", chunk_delay=0.002)

        mock_urlopen.side_effect = fake_urlopen

        service = SpeedTestService()
        service.PING_MUESTRAS = 3
        service.UP_MAX_RAFAGAS = 2
        service.UP_RAFAGA_BYTES = 65_536

        fases_vistas = set()
        resultado_box = []
        evento_fin = threading.Event()

        def on_prog(prog, fase, valor, etiqueta):
            fases_vistas.add(fase)

        def on_done(res):
            resultado_box.append(res)
            evento_fin.set()

        iniciado = service.iniciar_prueba_asincrona(
            dispositivos_aislados=1,
            on_progreso=on_prog,
            on_completado=on_done,
        )
        self.assertTrue(iniciado)
        self.assertTrue(evento_fin.wait(timeout=5.0))
        self.assertFalse(service.esta_en_ejecucion)

        self.assertEqual(len(resultado_box), 1)
        res = resultado_box[0]
        self.assertEqual(res.dispositivos_aislados, 1)
        self.assertGreater(res.ping_ms, 0.0)
        self.assertGreater(res.descarga_mbps, 0.0)
        self.assertGreater(res.subida_mbps, 0.0)
        self.assertTrue({"ping", "download", "upload", "done"}.issubset(fases_vistas))

    @patch("src.services.speedtest_service.urllib.request.urlopen")
    def test_cancelacion_limpia_y_bloqueo_concurrencia(self, mock_urlopen):
        def slow_urlopen(req, timeout=10.0, context=None):
            time.sleep(0.08)
            return _FakeHTTPResponse(b"")

        mock_urlopen.side_effect = slow_urlopen

        service = SpeedTestService()
        evento_cancelado = threading.Event()

        self.assertTrue(
            service.iniciar_prueba_asincrona(on_cancelado=evento_cancelado.set)
        )
        # No debe permitir una segunda prueba simultánea
        self.assertFalse(service.iniciar_prueba_asincrona())

        service.cancelar()
        self.assertTrue(evento_cancelado.wait(timeout=3.0))
        time.sleep(0.05)
        self.assertFalse(service.esta_en_ejecucion)

    @patch("src.services.speedtest_service.urllib.request.urlopen")
    def test_manejo_error_sin_conexion(self, mock_urlopen):
        mock_urlopen.side_effect = urllib.error.URLError("No internet")

        service = SpeedTestService()
        errores = []
        evento_error = threading.Event()

        def on_err(msg):
            errores.append(msg)
            evento_error.set()

        service.iniciar_prueba_asincrona(on_error=on_err)
        self.assertTrue(evento_error.wait(timeout=3.0))
        self.assertEqual(len(errores), 1)
        self.assertIn("Sin conexión", errores[0])
        time.sleep(0.05)
        self.assertFalse(service.esta_en_ejecucion)


if __name__ == "__main__":
    unittest.main()
