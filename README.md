# claude-agents-skills

Repositorio personal de configuración para Claude Code.

## Estructura

```
.claude/
├── agents/        ← Agentes personalizados
│   ├── investigador.md
│   ├── trading-bot.md
│   └── instalador.md
└── skills/        ← Skills personalizadas
    ├── research-vault.md
    ├── backup-install.md
    ├── fx-*/              ← Forex y oro en MetaTrader 5 (bot y dashboard)
    ├── trader-*/          ← Day trading de acciones
    ├── bucle/             ← Junta errores, los arregla con prueba y guarda lecciones
    ├── replica-*/         ← Replicar apps
    ├── find-skills/
    ├── task-observer/
    └── claude-automation-recommender/

instalaciones/     ← Respaldo de herramientas instaladas
└── ECC/
    ├── ECC-source.zip
    └── ECC-info.md
```

## Uso

Copiar `.claude/` a cualquier proyecto para activar los agentes y skills.

```powershell
Copy-Item -Recurse .\.claude\ C:\ruta\a\proyecto\
```

## Instalaciones respaldadas

| Tool | Versión | Fecha | Notas |
|------|---------|-------|-------|
| ECC (ecc-universal) | 2.0.0 | 2026-06-25 | Scaffolding multi-lenguaje |
| llm-council | 0.1.4 | 2026-06-25 | Consenso multi-LLM: responder → rankear → sintetizar |
| graphiti | 0.29.2 | 2026-06-25 | Grafos de conocimiento para memoria de agentes IA (27,969 ⭐) |
| graphify | skill | 2026-06-25 | Convierte código en grafo de conocimiento consultable (72,183 ⭐) |
| skill-seekers | 3.11.0 | 2026-12-05 | `python -m pip install "skill-seekers[video-full]" torch` |
| find-skills | skill | 2026-12-05 | Buscador de skills |
| replica-skill | 11 skills | 2026-12-05 | Replicar apps |
| day-trader-skill | 11 skills | 2026-12-05 | Day trading de acciones de EE.UU. |
| forex-trader-skill | 10 skills + bot | 2026-12-05 | Adaptado a Forex y oro con MT5, solo cuenta demo |
| claude-code-setup | skill | 2026-12-06 | Recomienda automatizaciones |
| task-observer | 3.14.0 | 2026-12-06 | Necesita bash (Git para Windows) |
| headroom | 0.45.0 | 2026-12-06 | `pip install --only-binary headroom-ai "headroom-ai[proxy]==0.45.0"` en un venv; sin conectar |
| omniroute | 3.8.55 | 2026-12-06 | `npm install -g --ignore-scripts --include=optional omniroute@3.8.55`; sin conectar |
| bucle | 1.0, skill propia | 2026-12-07 | Aprende de los errores de cada proyecto: `/bucle`. Para que anote sola: `python bucle.py ganchos poner` |
| claude-code-templates | 1.35.2 | 2026-12-30 | `npm install -g claude-code-templates@1.35.2`. Catálogo de agentes, skills y comandos |
| PowerShell | 7.7.1 | 2026-12-30 | `winget install --id Microsoft.PowerShell --exact`. Se abre con `pwsh` |

## Autores y licencias

Los textos completos están en `licencias/`, salvo task-observer, que incluye el suyo en su carpeta.

| Skills | Autor | Licencia |
|---|---|---|
| `trader-*` | [jakeschincariol/day-trader-skill](https://github.com/jakeschincariol/day-trader-skill) | MIT |
| `fx-*` | Adaptación de day-trader-skill para Forex, oro y MT5 | MIT (original) |
| `replica-*` | [jakeschincariol/replica-skill](https://github.com/jakeschincariol/replica-skill) | MIT |
| `find-skills` | [vercel-labs/skills](https://github.com/vercel-labs/skills) | MIT |
| `claude-automation-recommender` | [anthropics/claude-plugins-official](https://github.com/anthropics/claude-plugins-official) | Apache-2.0 |
| `graphify` | [Graphify-Labs/graphify](https://github.com/Graphify-Labs/graphify), con un cambio local | Apache-2.0 |
| `task-observer` | [Eoghan Henn y colaboradores](https://github.com/rebelytics/one-skill-to-rule-them-all) | CC BY 4.0 |
| `claude-code-templates` | [davila7/claude-code-templates](https://github.com/davila7/claude-code-templates) | MIT |

Las skills `fx-*` son una herramienta educativa, no asesoría financiera.
