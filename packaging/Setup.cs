// Offline setup for Windows 11 x64. Built with the inbox .NET Framework compiler.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Threading.Tasks;
using System.Windows.Forms;

[assembly: AssemblyTitle("VoiceChanger Setup")]
[assembly: AssemblyProduct("VoiceChanger")]
[assembly: AssemblyVersion("0.2.0.0")]

internal static class Setup
{
    static readonly string Self = Assembly.GetExecutingAssembly().Location;
    static readonly string Parent = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
    static readonly string Home = Path.Combine(Parent, "VoiceChanger");
    static readonly string Menu = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "VoiceChanger");
    static readonly string Driver = Path.Combine(Home, "driver", "VBCABLE_Driver_Pack46.zip");
    const string Marker = ".voicechanger-install-v1";
    const string Website = "https://www.vb-cable.com/";
    const string Donate = "https://shop.vb-audio.com/en/win-apps/11-vb-cable.html";

    [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)]
    struct Device {
        public ushort manufacturer, product;
        public uint version;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst=32)] public string name;
        public uint formats;
        public ushort channels, reserved;
        public uint support;
    }
    [DllImport("winmm.dll")] static extern uint waveInGetNumDevs();
    [DllImport("winmm.dll")] static extern uint waveOutGetNumDevs();
    [DllImport("winmm.dll")] static extern int waveInGetDevCapsW(UIntPtr id, out Device d, uint size);
    [DllImport("winmm.dll")] static extern int waveOutGetDevCapsW(UIntPtr id, out Device d, uint size);

    static bool HasCable() {
        bool input=false, output=false;
        uint size=(uint)Marshal.SizeOf(typeof(Device));
        Device d;
        for (uint i=0; i<waveInGetNumDevs(); i++)
            if (waveInGetDevCapsW((UIntPtr)i,out d,size-4)==0 &&
                d.name.IndexOf("CABLE Output (VB-Audio", StringComparison.OrdinalIgnoreCase)>=0) output=true;
        for (uint i=0; i<waveOutGetNumDevs(); i++)
            if (waveOutGetDevCapsW((UIntPtr)i,out d,size)==0 &&
                d.name.IndexOf("CABLE Input (VB-Audio", StringComparison.OrdinalIgnoreCase)>=0) input=true;
        return input && output;
    }

    static string Hash(Stream source) {
        using (var sha=SHA256.Create()) return BitConverter.ToString(sha.ComputeHash(source)).Replace("-","").ToLowerInvariant();
    }
    static void RefuseLinks(string path) {
        if ((File.GetAttributes(path) & FileAttributes.ReparsePoint)!=0)
            throw new IOException("Remove the folder link before continuing: "+path);
    }
    static string Child(string folder, string name) {
        var full=Path.GetFullPath(Path.Combine(folder,name));
        if (name.IndexOf(':')>=0 || name.StartsWith("\\") || name.StartsWith("/") ||
            !full.StartsWith(folder+"\\",StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("Unexpected path in this package.");
        return full;
    }

    // ZIP offsets count from the start of the appended archive, after the PE stub.
    sealed class Payload : Stream {
        readonly FileStream file;
        public readonly long Offset;
        public Payload() {
            file=File.OpenRead(Self);
            Offset=file.Length-Package.Size;
            if (Offset<1) throw new InvalidDataException("Run the full VoiceChanger setup executable.");
            Position=0;
        }
        public override bool CanRead { get{return true;} }
        public override bool CanWrite { get{return false;} }
        public override bool CanSeek { get{return true;} }
        public override long Length { get{return Package.Size;} }
        public override long Position { get{return file.Position-Offset;} set{Seek(value,SeekOrigin.Begin);} }
        public override long Seek(long offset, SeekOrigin origin) {
            long p=(origin==SeekOrigin.Begin ? 0 : origin==SeekOrigin.End ? Length : Position)+offset;
            if (p<0 || p>Length) throw new IOException("Invalid package offset.");
            file.Position=Offset+p;
            return p;
        }
        public override int Read(byte[] b,int start,int count) {return file.Read(b,start,count);}
        public override void Flush() {}
        public override void SetLength(long n) {throw new NotSupportedException();}
        public override void Write(byte[] b,int start,int count) {throw new NotSupportedException();}
        protected override void Dispose(bool disposing) {if(disposing) file.Dispose(); base.Dispose(disposing);}
    }

    static void Extract(string dest, IProgress<int> pct) {
        using (var data=new Payload()) {
            if (Hash(data)!=Package.Digest) throw new InvalidDataException("Damaged download. Get a fresh copy of setup.");
            data.Position=0;
            using (var z=new ZipArchive(data,ZipArchiveMode.Read,true)) {
                foreach (string required in new[]{"app.py","runtime/pythonw.exe","voicechanger/ui.py",
                                                   "driver/VBCABLE_Driver_Pack46.zip","assets/reader/python.exe"})
                    if (z.GetEntry(required)==null) throw new InvalidDataException("Missing "+required);
                if(dest==null) return; // /verify makes no changes.
                long total=z.Entries.Sum(e=>e.Length), copied=0;
                if(new DriveInfo(Path.GetPathRoot(dest)).AvailableFreeSpace<total+256L*1024*1024)
                    throw new IOException("Free at least 2.1 GB to install VoiceChanger.");
                int percent=-1;
                foreach(var e in z.Entries) {
                    string target=Child(dest,e.FullName);
                    Directory.CreateDirectory(Path.GetDirectoryName(target));
                    e.ExtractToFile(target,false);
                    copied+=e.Length;
                    int p=(int)(copied*100/total);
                    if(p!=percent) {pct.Report(p); percent=p;}
                }
            }
            // Keep only the small maintenance stub in the installation.
            using(var input=File.OpenRead(Self))
            using(var output=File.Create(Path.Combine(dest,"Maintenance.exe"))) {
                var stub=new byte[checked((int)data.Offset)];
                if(input.Read(stub,0,stub.Length)!=stub.Length) throw new IOException("Incomplete setup program.");
                output.Write(stub,0,stub.Length);
            }
            File.WriteAllText(Path.Combine(dest, Marker),"VoiceChanger 0.2");
        }
    }

    static void RequireOwned(string folder) {
        RefuseLinks(folder);
        if(!File.Exists(Path.Combine(folder,Marker)))
            throw new IOException("The destination is not a VoiceChanger installation. Move it aside first.");
    }
    static void RemoveFiles(string folder, bool keepMaintenance) {
        RequireOwned(folder);
        foreach (string child in new[]{"runtime","driver","voicechanger","infer","assets","notices"}) {
            string sub=Path.Combine(folder,child);
            if(Directory.Exists(sub)) {RefuseLinks(sub); Directory.Delete(sub,true);}
        }
        File.Delete(Path.Combine(folder,"app.py"));
        File.Delete(Path.Combine(folder,"INSTALL.md"));
        if(!keepMaintenance) {
            File.Delete(Path.Combine(folder,"Maintenance.exe"));
            File.Delete(Path.Combine(folder,Marker));
            if(!Directory.EnumerateFileSystemEntries(folder).Any()) Directory.Delete(folder);
        }
    }

    static void Deploy(IProgress<int> pct) {
        if(Directory.Exists(Home)) RequireOwned(Home);
        string stage=Path.Combine(Parent,"VoiceChanger-stage-"+Guid.NewGuid().ToString("N"));
        string backup=Path.Combine(Parent,"VoiceChanger-old-"+Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(stage);
        try {
            Extract(stage,pct);
            if(Directory.Exists(Home)) {
                Directory.Move(Home,backup);
                try {
                    var local=Path.Combine(backup,".local");
                    if(Directory.Exists(local)) {
                        RefuseLinks(local);
                        Directory.Move(local,Path.Combine(stage,".local"));
                    }
                    Directory.Move(stage,Home);
                } catch {
                    var old=Path.Combine(stage,".local");
                    if(Directory.Exists(old)) Directory.Move(old,Path.Combine(backup,".local"));
                    Directory.Move(backup,Home);
                    throw;
                }
                RemoveFiles(backup,false);
            } else Directory.Move(stage,Home);
        } finally {
            if(Directory.Exists(stage) && !Directory.Exists(Path.Combine(stage,".local")))
                Directory.Delete(stage,true);
        }
    }

    static void Shortcut(string name,string target,string args) {
        Directory.CreateDirectory(Menu);
        dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        dynamic link=shell.CreateShortcut(Path.Combine(Menu,name+".lnk"));
        link.TargetPath=Path.Combine(Home,target);
        link.Arguments=args;
        link.WorkingDirectory=Home;
        string icon=Path.Combine(Home,@"assets\VoiceChanger.ico");
        if(File.Exists(icon)) link.IconLocation=icon+",0";
        link.Save();
    }
    static void Remove() {
        RequireOwned(Home);
        if(MessageBox.Show("Close VoiceChanger first. Remove this app for your account? Your voices, settings, maintenance helper and shared VB-CABLE driver will stay on this PC.",
            "Remove VoiceChanger",MessageBoxButtons.YesNo,MessageBoxIcon.Question)!=DialogResult.Yes) return;
        RemoveFiles(Home,true);
        // Leave startup entries belonging to different installations alone.
        using (var run=Microsoft.Win32.Registry.CurrentUser.OpenSubKey(
                @"Software\Microsoft\Windows\CurrentVersion\Run",true)) {
            Func<string,string> quote = path=>path.Contains(" ") ? "\""+path+"\"" : path;
            var expected = quote(Path.Combine(Home,@"runtime\pythonw.exe"))+" "+
                           quote(Path.Combine(Home,"app.py"))+" --tray";
            if(run!=null && String.Equals(run.GetValue("VoiceChanger") as string,expected,StringComparison.OrdinalIgnoreCase))
                run.DeleteValue("VoiceChanger",false);
        }
        File.Delete(Path.Combine(Menu,"VoiceChanger.lnk"));
        File.Delete(Path.Combine(Menu,"Remove VoiceChanger.lnk"));
        if(Directory.Exists(Menu) && !Directory.EnumerateFileSystemEntries(Menu).Any()) Directory.Delete(Menu);
        MessageBox.Show("VoiceChanger was removed. Your data remains in "+Path.Combine(Home,".local"),"VoiceChanger");
    }

    static void DriverSetup(bool confirm) {
        if(HasCable()) {
            if(confirm) MessageBox.Show("Both endpoints are already available. Restart VoiceChanger to rescan.","VB-CABLE");
            return;
        }
        if(confirm && MessageBox.Show("Open the bundled VB-CABLE driver wizard? Windows will request administrator approval. This donationware driver is by VB-Audio at www.vb-cable.com. Restart Windows after installation.",
                "Finish audio setup",MessageBoxButtons.OKCancel)!=DialogResult.OK) return;
        var tmp=Path.Combine(Path.GetTempPath(),"VoiceChanger-Cable-"+Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(tmp);
        try {
            using(var f=File.OpenRead(Driver)) {
                if(Hash(f)!=Package.Driver) throw new InvalidDataException("Invalid VB-CABLE package. Run VoiceChanger setup again.");
                f.Position=0;
                using(var z=new ZipArchive(f,ZipArchiveMode.Read))
                    foreach(var entry in z.Entries) entry.ExtractToFile(Child(tmp,entry.FullName),false);
            }
            var wizard=new ProcessStartInfo(Path.Combine(tmp,"VBCABLE_Setup_x64.exe")) {
                WorkingDirectory=tmp,UseShellExecute=true,Verb="runas"
            };
            using(var process=Process.Start(wizard)) process.WaitForExit();
            MessageBox.Show(HasCable() ? "Both endpoints were detected. Restart Windows to finish driver setup." :
                "If you installed VB-CABLE, restart Windows to finish. You can use private preview without it.",
                "VoiceChanger");
        } catch(System.ComponentModel.Win32Exception ex) {
            if(ex.NativeErrorCode!=1223) throw;
            MessageBox.Show("Driver approval was cancelled. Private preview is available.","VoiceChanger");
        } finally {
            if(Directory.Exists(tmp)) Directory.Delete(tmp,true);
        }
    }

    sealed class Window : Form {
        readonly Label state=new Label {Left=28,Top=268,Width=520,Height=38};
        readonly ProgressBar bar=new ProgressBar {Left=28,Top=235,Width=515,Height=12};
        readonly CheckBox driver=new CheckBox {Left=28,Top=119,Width=520,Height=28};
        readonly Button install=new Button {Left=386,Top=312,Width=156,Height=40,Text="Install"};
        readonly Button cancel=new Button {Left=266,Top=312,Width=110,Height=40,Text="Cancel"};
        bool busy;
        public Window() {
            Text="VoiceChanger Setup";
            ClientSize=new Size(572,378);
            Font=new Font("Segoe UI",10);
            FormBorderStyle=FormBorderStyle.FixedDialog;
            StartPosition=FormStartPosition.CenterScreen;
            MaximizeBox=false;
            BackColor=Color.White;
            Controls.Add(new Label {Text="VoiceChanger",Font=new Font("Segoe UI",20,FontStyle.Bold),
                                    Left=24,Top=16,Width=500,Height=44});
            Controls.Add(new Label {Left=28,Top=67,Width=515,Height=49,
                Text="Offline setup for this Windows account. Close VoiceChanger before updating. Imported voices and settings are kept."});
            driver.Enabled=!HasCable();
            driver.Checked=driver.Enabled;
            driver.Text=driver.Enabled ? "Set up VB-CABLE for Discord (administrator approval)" :
                                         "VB-CABLE detected. Your current driver will be kept.";
            Controls.Add(driver);
            Controls.Add(new Label {Left=28,Top=151,Width=520,Height=24,Text="VB-CABLE is donationware by VB-Audio. A restart may be required."});
            var web=new LinkLabel{Left=28,Top=179,Width=176,Height=26,Text="www.vb-cable.com"};
            var donate=new LinkLabel{Left=206,Top=179,Width=320,Height=26,Text="Donate or purchase a license"};
            web.LinkClicked+=(s,e)=>Process.Start(Website);
            donate.LinkClicked+=(s,e)=>Process.Start(Donate);
            state.Text=Home;
            Controls.AddRange(new Control[]{web,donate,bar,state,install,cancel});
            if(Directory.Exists(Home)) install.Text="Update or repair";
            cancel.Click+=(s,e)=>Close();
            FormClosing+=(s,e)=>{if(busy) e.Cancel=true;};
            install.Click+=Install;
        }
        async void Install(object sender,EventArgs e) {
            var progress=new Progress<int>(p=>{bar.Value=p;state.Text="Installing files    "+p+"%";});
            busy=true;
            install.Enabled=cancel.Enabled=driver.Enabled=false;
            state.Text="Checking package integrity...";
            try {
                await Task.Run(()=>Deploy(progress));
                Shortcut("VoiceChanger",@"runtime\pythonw.exe","-B app.py");
                Shortcut("Remove VoiceChanger","Maintenance.exe","/uninstall");
                if(driver.Checked) {
                    state.Text="Waiting for the VB-Audio wizard...";
                    await Task.Run(()=>DriverSetup(false));
                }
                busy=false;
                if(MessageBox.Show(this,"Installed. Launch VoiceChanger now? You can also open it from Start.",
                        Text,MessageBoxButtons.YesNo)==DialogResult.Yes)
                    Process.Start(new ProcessStartInfo(Path.Combine(Home,@"runtime\pythonw.exe"),"-B app.py"){WorkingDirectory=Home});
                Close();
            } catch(Exception ex) {
                busy=false;
                cancel.Enabled=install.Enabled=true;
                driver.Enabled=!HasCable();
                state.Text="Setup stopped. Close VoiceChanger before retrying.";
                MessageBox.Show(this,ex.Message,Text,MessageBoxButtons.OK,MessageBoxIcon.Warning);
            }
        }
    }

    [STAThread]
    static int Main(string[] args) {
        bool verify=args.Length==1 && args[0]=="/verify";
        try {
            if(verify) {Extract(null,null); return 0;}
            Application.EnableVisualStyles();
            if(args.Length==1 && args[0]=="/driver") DriverSetup(true);
            else if(args.Length==1 && args[0]=="/uninstall") Remove();
            else Application.Run(new Window());
            return 0;
        } catch(Exception ex) {
            if(!verify) MessageBox.Show(ex.Message,"VoiceChanger Setup",MessageBoxButtons.OK,MessageBoxIcon.Error);
            return 1;
        }
    }
}
