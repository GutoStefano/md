"""Contorno dos municípios para o zoom do mapa da aba Início (app/malhas.py)."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import malhas


MALHA = {"type": "FeatureCollection", "features": [
    {"type": "Feature", "properties": {"codarea": "3550308"},
     "geometry": {"type": "Polygon", "coordinates": [[[-46.612345678, -23.5], [-46.7, -23.6], [-46.6, -23.7], [-46.612345678, -23.5]]]}},
    {"type": "Feature", "properties": {"codarea": "3509502"},
     "geometry": {"type": "MultiPolygon", "coordinates": [[[[-47.0, -22.9], [-47.1, -22.95], [-47.05, -23.0], [-47.0, -22.9]]],
                                                          [[[-47.2, -22.8], [-47.25, -22.85], [-47.2, -22.9], [-47.2, -22.8]]]]}},
    {"type": "Feature", "properties": {"codarea": "9999999"}, "geometry": {"type": "Point", "coordinates": [-47, -23]}},
]}
NOMES = [{"id": 3550308, "nome": "São Paulo"}, {"id": 3509502, "nome": "Campinas"}]


class TestMalhas(unittest.TestCase):
    def test_montar_junta_nome_e_arredonda(self):
        d = malhas.montar(MALHA, NOMES)
        self.assertEqual([m["nome"] for m in d["mun"]], ["São Paulo", "Campinas"])   # o Point fica de fora
        self.assertEqual(d["mun"][0]["g"][0][0], [-46.6123, -23.5])
        self.assertEqual(len(d["mun"][1]["g"]), 2)                                     # MultiPolygon: 2 anéis

    def test_uf_invalida(self):
        self.assertIsNone(malhas.municipios("XX"))
        self.assertIsNone(malhas.municipios(""))

    def test_baixa_uma_vez_e_guarda(self):
        with tempfile.TemporaryDirectory() as tmp:
            chamadas = []

            def falso(url, timeout=0):
                chamadas.append(url)
                return MALHA if "malhas" in url else NOMES
            with mock.patch.object(malhas.config, "DATA_DIR", Path(tmp)), mock.patch.object(malhas, "_http_json", falso):
                a = malhas.municipios("sp")
                b = malhas.municipios("SP")
            self.assertEqual(len(chamadas), 2)                                         # malha + nomes, só na 1ª vez
            self.assertEqual(a, b)
            self.assertTrue(os.path.exists(os.path.join(tmp, "geo", "malha_SP.json")))
            self.assertEqual(json.loads(Path(tmp, "geo", "malha_SP.json").read_text(encoding="utf-8"))["uf"], "SP")

    def test_sem_internet(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(malhas.config, "DATA_DIR", Path(tmp)), mock.patch.object(malhas, "_http_json", lambda *a, **k: None):
                self.assertIsNone(malhas.municipios("RJ"))
            self.assertFalse(os.path.exists(os.path.join(tmp, "geo", "malha_RJ.json")))


if __name__ == "__main__":
    unittest.main()
