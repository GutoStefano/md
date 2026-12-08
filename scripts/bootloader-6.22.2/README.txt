Lançador (bootloader) do PyInstaller 6.22.2 compilado por nós, para reduzir falso positivo de antivírus.

Como foi gerado (19/10/2026):
- Código: pyinstaller-6.22.2.tar.gz do PyPI (sha256 89b65a3ad07d9dd5832253e37bc45f31872d10d7f9d5c9fd0fdd6088a83829dd)
- Compilador: WinLibs MinGW-w64 GCC 16.2.0 UCRT r2 (winlibs-x86_64-posix-seh-gcc-16.2.0-mingw-w64ucrt-14.0.0-r2.zip,
  sha256 d5dbafc4a170e762ca6143151ec918fb9e2c72736fb14cd704abebc6bdd5276a), em %LOCALAPPDATA%\BatisAnalyser\_toolchain
- Comando (na pasta bootloader do código):  python waf distclean all --gcc --target-arch=64bit
  (no Python embutido, rodar via runpy com a pasta atual no sys.path)
- Só depende de DLLs do Windows (UCRT, KERNEL32, USER32...).

Se o PyInstaller for atualizado, recompile para a nova versão e crie scripts\bootloader-<versão>\ com run.exe e runw.exe.
scripts\usar_bootloader.py instala o lançador antes de cada build (o original fica em _toolchain\bootloader-original).
