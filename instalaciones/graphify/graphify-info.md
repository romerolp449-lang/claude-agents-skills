# graphify

- **Versión:** 0.9.127 (paquete de PyPI: `graphifyy`, con dos "y")
- **Fecha:** 2026-12-06 (reinstalado; antes 2026-06-25)
- **Fuente:** https://github.com/Graphify-Labs/graphify (antes safishamsi/graphify), licencia Apache-2.0
- **Programa:** `%USERPROFILE%\tools\graphify` (entorno propio de Python)
- **Skill:** `~/.claude/skills/graphify`, con un cambio local: busca primero ese entorno

## Uso
- `/graphify <carpeta>` en Claude Code: código, documentos, imágenes y video
- `graphify update <carpeta>`: solo código, en la PC y sin IA
- `graphify query "pregunta"`: consulta el mapa; `graphify-out/graph.html` lo muestra

## Restaurar
```powershell
python -m venv $env:USERPROFILE\tools\graphify
& $env:USERPROFILE\tools\graphify\Scripts\python.exe -m pip install graphifyy==0.9.127
```
Después, copiar la carpeta de la skill a `~/.claude/skills/`.