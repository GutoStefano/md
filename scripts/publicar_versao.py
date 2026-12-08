# -*- coding: utf-8 -*-
"""Publica a versão atual (dist/) no servidor do MergeDesk (Cloudflare KV):
  - MergeDesk_Setup.exe  -> download público do site (/instalador)
  - MergeDesk.exe         -> atualização automática dos apps com licença ativa (/latest, /download)
Uso:  python scripts/publicar_versao.py "Notas da versão (opcional)"
Requer o wrangler logado (npx wrangler login). Caminho do wrangler: variável WRANGLER ou o padrão abaixo."""
import hashlib, json, os, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import __version__  # noqa: E402

NAMESPACE_ID = "6fad2e11613d478a9f4ebb003380bcc5"   # KV "LICENSES" do worker sf-analyser-licencas
PART = 20 * 1024 * 1024                              # cada valor do KV aceita até 25 MiB
# wrangler fixo em _toolchain (a cópia antiga numa pasta temporária foi limpa pelo Windows em out/2026)
WRANGLER = os.environ.get("WRANGLER") or str(Path(os.environ["LOCALAPPDATA"]) / "BatisAnalyser" / "_toolchain" / "wr" / "node_modules" / ".bin" / "wrangler.cmd")
NOTES = sys.argv[1] if len(sys.argv) > 1 else ""


NODE_DIR = os.environ.get("NODE_DIR", r"C:\nodert\node-v22.14.0-win-x64")   # Node portátil (o wrangler precisa dele)
ENV = {**os.environ, "PATH": NODE_DIR + os.pathsep + os.environ.get("PATH", "")}


def kv_put(key: str, path: str) -> None:
    subprocess.run([WRANGLER, "kv", "key", "put", key, "--path", path, "--namespace-id", NAMESPACE_ID, "--remote"],
                   check=True, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(ROOT / "server" / "license-worker"), shell=False, env=ENV)


def publish(name: str, file: Path) -> dict:
    data = file.read_bytes()
    parts = [data[i:i + PART] for i in range(0, len(data), PART)]
    with tempfile.TemporaryDirectory() as td:
        for i, chunk in enumerate(parts):
            pth = Path(td) / f"{name}.{i}"
            pth.write_bytes(chunk)
            kv_put(f"dist:{name}:{i}", str(pth))
            print(f"  {name}: parte {i + 1}/{len(parts)} enviada")
        meta = {"version": __version__, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                "parts": len(parts), "notes": NOTES, "file": file.name}
        mp = Path(td) / f"{name}.json"
        mp.write_text(json.dumps(meta), encoding="utf-8")
        kv_put(f"dist:{name}", str(mp))       # metadado por último: só "vira" a versão nova quando tudo subiu
    return meta


def defender_ok(f: Path) -> None:
    """Varre o arquivo com o Microsoft Defender antes de publicar; qualquer ameaça (mesmo falso positivo) para tudo."""
    mp = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Windows Defender" / "MpCmdRun.exe"
    if not mp.exists():
        print(f"  aviso: Microsoft Defender não encontrado; {f.name} publicado sem a varredura")
        return
    r = subprocess.run([str(mp), "-Scan", "-ScanType", "3", "-File", str(f.resolve()), "-DisableRemediation"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0 or "found no threats" not in r.stdout:
        raise SystemExit(f"O Defender acusou ou não conseguiu verificar {f.name}; nada foi publicado.\n{r.stdout[-800:]}")
    print(f"  Defender: {f.name} sem ameaças")


if __name__ == "__main__":
    dist = ROOT / "dist"
    files = (("exe", "MergeDesk.exe"), ("setup", "MergeDesk_Setup.exe"))
    for name, fn in files:
        if not (dist / fn).exists():
            raise SystemExit(f"Falta {dist / fn}. Rode scripts\\build_installer.bat antes.")
        defender_ok(dist / fn)
    for name, fn in files:
        f = dist / fn
        m = publish(name, f)
        print(f"ok {fn}: v{m['version']} · {m['size'] / 1e6:.1f} MB · {m['parts']} partes")
