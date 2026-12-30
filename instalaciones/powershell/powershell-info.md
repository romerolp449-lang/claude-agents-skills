# PowerShell 7

- **Versión:** 7.7.1
- **Fecha:** 2026-12-30
- **Fuente:** https://github.com/PowerShell/PowerShell, licencia MIT (instalado con winget)
- **Nota:** convive con Windows PowerShell 5.1, no lo reemplaza. No se guarda copia del instalador: winget lo descarga de Microsoft

## Uso
- `pwsh` abre PowerShell 7
- `powershell` abre el 5.1 de Windows

## Restaurar
```powershell
winget install --id Microsoft.PowerShell --exact --source winget
```

## Actualizar
```powershell
winget upgrade --id Microsoft.PowerShell
```
