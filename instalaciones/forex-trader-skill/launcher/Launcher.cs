// Tiny launcher for the fx bot: opens a console window that runs control.py up|down.
// Build: csc /target:winexe /define:UP /out:"PRENDER TODO.exe" Launcher.cs   (or /define:DOWN)
using System;
using System.Diagnostics;
using System.IO;

class Launcher
{
    const string Python = @"C:\Users\Leo\AppData\Local\Programs\Python\Python312\python.exe";
    const string Control = @"C:\Users\Leo\.claude\skills\fx-trader\control.py";
    const string WorkDir = @"C:\Users\Leo\forex-trading";
#if UP
    const string Cmd = "up";
    const string Title = "PRENDER TODO - Bot del oro";
#else
    const string Cmd = "down";
    const string Title = "APAGAR TODO - Bot del oro";
#endif

    static void Main()
    {
        if (!File.Exists(Python) || !File.Exists(Control))
        {
            Process.Start(new ProcessStartInfo("cmd.exe",
                "/c echo No encuentro Python o el bot. Revisa la instalacion. & pause") { UseShellExecute = true });
            return;
        }
        Directory.CreateDirectory(WorkDir);
        string args = "/c \"title " + Title + " & chcp 65001 >nul & \"" + Python + "\" \"" + Control + "\" " + Cmd +
                      " & echo. & echo Presiona una tecla para cerrar esta ventana. & pause >nul\"";
        var psi = new ProcessStartInfo("cmd.exe", args) { WorkingDirectory = WorkDir, UseShellExecute = true };
        Process.Start(psi);
    }
}
