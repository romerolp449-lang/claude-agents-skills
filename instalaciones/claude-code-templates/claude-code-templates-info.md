# claude-code-templates

- **Versión:** 1.35.2 (paquete de npm: `claude-code-templates`)
- **Fecha:** 2026-12-30
- **Fuente:** https://github.com/davila7/claude-code-templates, licencia MIT
- **Requisitos:** Node.js y npm
- **Qué es:** catálogo e instalador de agentes, comandos, skills, hooks y MCP para Claude Code. Catálogo web: https://www.aitmpl.com

## Uso
- `claude-code-templates --search "tema"`: busca en el catálogo, no instala nada
- `claude-code-templates --agent categoria/nombre`: instala un agente en la carpeta actual (también `--skill`, `--command`, `--mcp`, `--hook`)
- `claude-code-templates --analytics`: tablero local de uso de Claude Code
- `claude-code-templates --health-check`: revisa la instalación de Claude Code

## Datos de uso
Envía estadísticas de uso a aitmpl.com. Se apagan con la variable de entorno `CCT_NO_TRACKING=true`.

## Restaurar
```powershell
npm install -g claude-code-templates@1.35.2
```
