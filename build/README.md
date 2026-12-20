# Bibliotecas compiladas do rcheevos

- `librcheevos.so` — Linux x86_64 (usada pelo PyInstaller Linux)
- `librcheevos.dll` — Windows x86_64, MinGW-w64 (usada pelo PyInstaller Windows)
- `librcheevos.dylib` — macOS universal (x86_64 + arm64), osxcross/Clang
- `packaging/android/app/src/main/jniLibs/{arm64-v8a,x86_64}/librcheevos.so` —
  Android (API 24+) compilada com o Android NDK r27c:
  `aarch64-linux-android24-clang` e `x86_64-linux-android24-clang`, flags
  `-O2 -fPIC -shared -DRC_SHARED` sobre `src/runtime/*.c src/util/*.c`.

Todas foram compiladas com `RC_SHARED` a partir de
https://github.com/RetroAchievements/rcheevos (licença MIT em
`LICENSES/rcheevos-MIT.txt`). Os scripts de empacotamento apenas copiam estas
bibliotecas para o bundle; para recompilar, use o código-fonte oficial do
rcheevos e os compiladores cruzados correspondentes.
