// Exercise the exact setup extraction path in an empty build workspace. No UI or installation.
using System;
using System.IO;
using System.Reflection;

class SmokeExtract {
    static void Main(string[] args) {
        var file = Path.GetFullPath(args[0]);
        var dest = Path.GetFullPath(args[1]);
        if (!dest.StartsWith(Path.GetFullPath(Environment.CurrentDirectory) + "\\", StringComparison.OrdinalIgnoreCase) ||
            Directory.Exists(dest)) throw new Exception("Expected a fresh staging folder");
        Directory.CreateDirectory(dest);
        var setup = Assembly.LoadFile(file).GetType("Setup");
        var flags = BindingFlags.NonPublic | BindingFlags.Static;
        var progress = new Progress<int>();
        Console.WriteLine("Active VB-CABLE pair detected on build PC: " +
                          setup.GetMethod("HasCable", flags).Invoke(null, null));
        setup.GetMethod("Extract", flags).Invoke(null, new object[]{dest, progress});
        if (!File.Exists(Path.Combine(dest, "Maintenance.exe"))) throw new Exception("No maintenance helper");
    }
}
